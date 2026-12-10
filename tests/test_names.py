"""What a host name is allowed to tell netmapper: the dialect, the roles it
suggests, and the logins it is allowed to stop (decision 0034).

Three things are worth a test here and they are not the same thing. The dialect
is a translation and has edges - `x` is a letter and never the letter x. The
role patterns decide what a plan says about a hundred devices nobody will ever
log in to, so they must never overwrite what a device said about itself. And
`[dial]` decides who gets logged in to, which is the one thing in this file that
touches somebody's network.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Estate

from netmapper.collect import Discovery, Options
from netmapper.config import ConfigError, load
from netmapper.model import Device, Role, Source, Status
from netmapper.names import DialRules, Pattern, PatternError, RoleRules, parse_patterns

LAB = {
    "10.99.0.11": "fe-9.4-gns3-lab6-fe-01",
    "10.99.0.12": "fe-9.4-gns3-lab6-fe-02",
    "10.99.0.13": "fe-9.4-gns3-lab6-fe-03",
    "10.99.0.14": "fe-9.4-gns3-lab6-fe-04",
}
SEED = "10.99.0.11"


# ------------------------------------------------------------------- the dialect


@pytest.mark.parametrize(
    ("pattern", "name", "expected"),
    [
        # the estate's own switch, router, firewall and load balancer patterns
        ("??-??-s00-??*", "gx-11-s72-p1", True),
        ("??-??-s00-??*", "gx-11-s72-p1.fra.example.net", True),
        ("??-??-s00-??*", "gx-11-j72-p1", False),  # j is not the literal s
        ("??-??-j00-??*", "gx-11-j01-p1", True),
        ("fw-???-???*", "fw-fra-dmz01.example.net", True),
        ("fw-???-???*", "fwfradmz01", False),  # the dashes are literal
        ("adc-???-???*", "adc-fra-web01", True),
        # 0 is a digit and x is a letter, never themselves
        ("s00", "s72", True),
        ("s00", "sxx", False),
        ("xx-00", "ab-12", True),
        ("xx-00", "a1-12", False),
        # a separator-free pattern is matched against each segment as well
        ("s00", "gx-11-s72-p1", True),
        ("s00", "gx-11-j72-p1", False),
        ("s00", "gx-11-s72-p1.fra.example.net", True),
        # one with separators in it is positional, always
        ("s00-??", "gx-11-s72-p1", False),
        # * is anywhere, so a middle and a domain are both sayable
        ("*-s72-*", "gx-11-s72-p1", True),
        ("*.fra.example.net", "gx-11-s72-p1.fra.example.net", True),
        ("*.fra.example.net", "gx-11-s72-p1.ber.example.net", False),
        # and a backslash is how you mean the character
        (r"g\x-11-*", "gx-11-anything", True),
        (r"g\x-11-*", "ga-11-anything", False),
        # case and a quoted name a switch printed are not the caller's problem
        ("??-??-s00-??*", "GX-11-S72-P1", True),
        ("??-??-s00-??*", '"gx-11-s72-p1"', True),
        ("??-??-s00-??*", "", False),
    ],
)
def test_the_dialect_is_the_one_naming_standards_are_written_in(
    pattern: str, name: str, expected: bool
) -> None:
    assert Pattern.parse(pattern).matches(name) is expected


def test_a_pattern_that_cannot_be_compiled_says_so_rather_than_matching_nothing() -> None:
    """A broken pattern is a config error, never a quiet "nothing matched"."""
    with pytest.raises(PatternError):
        Pattern.parse("   ")
    with pytest.raises(PatternError):
        Pattern.parse("gx-11-\\")


def test_a_regex_in_a_pattern_is_text_and_not_a_regex() -> None:
    """The dialect is the whole language. Anything else is literal, so a pattern
    somebody pasted out of a different tool fails to match rather than matching
    half the estate.
    """
    assert Pattern.parse("gx.*").matches("gx-11-s72-p1") is False
    assert Pattern.parse("gx.*").matches("gx.anything") is True


# --------------------------------------------------------------------- the roles


def _rules() -> RoleRules:
    return load(Path("netmapper.toml.example")).roles


def test_a_name_says_what_a_device_nobody_read_probably_is() -> None:
    """The point of the whole feature: the ring around the fabric, readable."""
    devices = [
        Device(id="1", name="gx-11-s72-p1"),
        Device(id="2", name="gx-11-j01-p1"),
        Device(id="3", name="fw-fra-dmz01"),
        Device(id="4", name="adc-fra-web01"),
        Device(id="5", name="printer-3"),
    ]
    assert _rules().classify(devices) == 4
    assert [device.role for device in devices] == [
        Role.ACCESS,
        Role.ROUTER,
        Role.FIREWALL,
        Role.LOADBALANCER,
        Role.UNKNOWN,
    ]


def test_a_guess_from_a_name_carries_the_weakest_evidence_there_is() -> None:
    """0005 wants the reason on the plan, and 0032 wants it ranked for what it
    is: a convention somebody follows, below even "it answered a ping".
    """
    device = Device(id="1", name="fw-fra-dmz01")
    _rules().classify([device])
    assert [item.source for item in device.evidence] == [Source.NAME]
    assert "fw-???-???*" in device.evidence[0].detail
    assert Source.NAME.confidence < Source.PING.confidence


def test_what_a_box_said_about_itself_always_wins() -> None:
    """A device that was read has a role from its own output. A naming
    convention never overwrites one - that is the whole of 0032 applied here.
    """
    read = Device(id="1", name="fw-fra-dmz01", status=Status.READ, role=Role.ROUTER)
    assert _rules().classify([read]) == 0
    assert read.role is Role.ROUTER
    assert read.evidence == []


def test_the_first_pattern_that_matches_wins() -> None:
    """Order in the file is the tie-break, so a specific line can precede a
    broad one without the broad one having to be rewritten.
    """
    rules = load(Path("netmapper.toml.example")).roles
    assert rules.guess("gx-11-s72-p1") is not None
    role, pattern = rules.guess("gx-11-s72-p1")  # type: ignore[misc]
    assert (role, pattern.text) == (Role.ACCESS, "??-??-s00-??*")


# ------------------------------------------------------------------ who to dial


def test_never_beats_only() -> None:
    """The two lists are not symmetrical: one is where the crawl should go, the
    other is a box somebody knows it must stay off.
    """
    rules = DialRules(only=parse_patterns(["fw-*"]), never=parse_patterns(["fw-???-???*"]))
    assert "never dial" in rules.refusal("fw-fra-dmz01")


def test_only_refuses_everything_it_does_not_name() -> None:
    rules = DialRules(only=parse_patterns(["??-??-s00-??*"]))
    assert rules.refusal("gx-11-s72-p1") == ""
    assert "dials only" in rules.refusal("gx-11-j01-p1")
    # Nothing to match against is not a match. A box known only by an address
    # is not quietly let through an allow list.
    assert rules.refusal("10.0.0.9") != ""
    assert rules.refusal("") != ""


def test_no_lists_at_all_means_no_opinion() -> None:
    rules = DialRules()
    assert rules.restricts is False
    assert rules.refusal("anything") == ""
    assert rules.gatekept(["anything"]) == ""


def test_through_asks_about_the_path_and_not_the_device() -> None:
    """`--through` is the direction gate: a device is in if it, or anything
    between it and the seed, matched. The seed is left off the path by the
    caller, because everything is reached through the seed.
    """
    rules = DialRules(through=parse_patterns(["??-12-*"]))
    assert rules.gatekept(["gx-11-s01-p1"]) != ""
    assert rules.gatekept(["gx-13-s01-p1", "gx-12-s99-p1"]) == ""
    assert rules.gatekept(["gx-12-s99-p1"]) == ""


def test_the_bounds_line_says_what_the_gates_are() -> None:
    """A run prints its own limits before it opens a session (0028), and a gate
    nobody can see is a gate nobody trusts.
    """
    rules = DialRules(
        only=parse_patterns(["??-??-s00-??*"]),
        never=parse_patterns(["fw-*"]),
        through=parse_patterns(["??-12-*"]),
    )
    assert rules.describe() == "dials only ??-??-s00-??*; never fw-*; only via ??-12-*"


# ------------------------------------------------------------------- in a run


@pytest.fixture
def lab(estate: object) -> Estate:
    return estate(dict(LAB))  # type: ignore[operator, no-any-return]


def _unread(plan: object) -> set[str]:
    return {
        device.label
        for device in plan.devices.values()  # type: ignore[attr-defined]
        if device.status is not Status.READ
    }


def test_a_name_on_never_is_not_dialled_even_inside_the_fabric(lab: Estate) -> None:
    """The one gate that binds the fabric too.

    Every other limit treats a fabric member as ours by definition (0006).
    `never` is somebody saying the box is not ours to touch, and the answer to
    that is not "except in the fabric".
    """
    options = Options(dial_rules=DialRules(never=parse_patterns(["fe-04"])))
    plan = Discovery(lab, options=options).run(SEED)

    assert "10.99.0.14" not in lab.dialled
    assert _unread(plan) == {"fe-04"}
    # still on the plan, with the line of config that kept us out
    assert any('never dial "fe-04"' in finding.title for finding in plan.findings)


def test_only_narrows_a_run_to_the_names_it_lists(lab: Estate) -> None:
    options = Options(dial_rules=DialRules(only=parse_patterns(["fe-01", "fe-02"])))
    plan = Discovery(lab, options=options).run(SEED)

    assert sorted(lab.dialled) == ["10.99.0.11", "10.99.0.12"]
    assert _unread(plan) == {"fe-03", "fe-04"}


def test_through_reads_one_direction_and_leaves_the_rest_on_the_plan(lab: Estate) -> None:
    """The lab is a star from the seed's point of view, so a `--through` here is
    "this member and nothing else". The direction is the same question asked of
    a longer path: `gatekept` is where that is tested.
    """
    options = Options(dial_rules=DialRules(through=parse_patterns(["fe-02"])))
    plan = Discovery(lab, options=options).run(SEED)

    assert sorted(lab.dialled) == ["10.99.0.11", "10.99.0.12"]
    assert _unread(plan) == {"fe-03", "fe-04"}
    assert any("--through" in finding.title for finding in plan.findings)


def test_the_seed_is_never_gated_by_its_own_name(lab: Estate) -> None:
    """A gate is about where the crawl went, not about what somebody typed.

    Dialling the seed is the one login a person asked for explicitly, and a run
    that refuses it would be a run that does nothing and says a name pattern is
    why.
    """
    options = Options(dial_rules=DialRules(only=parse_patterns(["nothing-like-this-*"])))
    plan = Discovery(lab, options=options).run(SEED)

    assert lab.dialled == [SEED]
    assert plan.devices["0c52.cf92.0084"].status is Status.READ


def test_depth_zero_reads_the_seed_and_still_names_the_whole_fabric(lab: Estate) -> None:
    """The tightest run there is, and the answer to "where am I": one login,
    every fabric member named from the roster, nothing else touched.
    """
    plan = Discovery(lab, options=Options(max_hops=0)).run(SEED)

    assert lab.dialled == [SEED]
    assert len(plan.devices) == 4
    assert _unread(plan) == {"fe-02", "fe-03", "fe-04"}


# --------------------------------------------------------------- from the file


def test_the_file_is_where_the_patterns_live(tmp_path: Path) -> None:
    """The point of 0034: a naming standard that changes is a config edit."""
    path = tmp_path / "netmapper.toml"
    path.write_text(
        "depth = 1\nexpand_hops = 0\n\n"
        '[roles]\nfirewall = ["fw-???-???*"]\n\n'
        '[dial]\nonly = ["??-??-s00-??*"]\nnever = ["fw-*"]\n'
    )
    config = load(path)
    options = config.options()

    assert (config.depth, options.max_hops, options.expand_hops) == (1, 1, 0)
    assert options.dial_rules.describe() == "dials only ??-??-s00-??*; never fw-*"
    assert config.roles.guess("fw-fra-dmz01") is not None


def test_a_flag_narrows_what_the_file_said_and_never_widens_it(tmp_path: Path) -> None:
    """`--never-dial` adds to the file's list. There is no flag that removes
    one: a limit written down for the estate is not for one run to drop.
    """
    path = tmp_path / "netmapper.toml"
    path.write_text('[dial]\nnever = ["fw-*"]\n')
    options = load(path).options(never_dial=["adc-*"], through=["??-12-*"])
    assert [p.text for p in options.dial_rules.never] == ["fw-*", "adc-*"]
    assert [p.text for p in options.dial_rules.through] == ["??-12-*"]


def test_the_file_sets_the_depth_and_the_flag_is_layered_on_in_cli(tmp_path: Path) -> None:
    """`options()` is the file's answer. What was typed is `cli`'s to apply on
    top of it, so a flag that was not given cannot overwrite a setting that was
    (0039).
    """
    path = tmp_path / "netmapper.toml"
    path.write_text("depth = 4\n")
    assert load(path).options().max_hops == 4


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('[roles]\nswich = ["x*"]\n', "not a device class"),
        ("[roles]\nfirewall = 7\n", "list of strings"),
        ('[roles]\nfirewall = ["  "]\n', "empty pattern"),
        ('[dial]\nonyl = ["x*"]\n', "[dial] has onyl"),
        ('[dial]\nonly = "gx-*"\n', "list of strings"),
        ('[dial]\nnever = ["gx-\\\\"]\n', "backslash"),
        ("depth = -1\n", "at least 0"),
        ("expand_hops = -1\n", "at least 0"),
    ],
)
def test_a_bad_pattern_or_a_typo_is_an_error_with_the_file_in_it(
    tmp_path: Path, body: str, expected: str
) -> None:
    """A silently ignored line here is a limit somebody believes is in force."""
    path = tmp_path / "netmapper.toml"
    path.write_text(body)
    with pytest.raises(ConfigError) as raised:
        load(path)
    assert expected in str(raised.value)
    assert str(path) in str(raised.value)
