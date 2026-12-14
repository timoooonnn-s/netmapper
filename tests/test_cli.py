"""The five verbs, driven the way a person drives them.

`main` takes a dialler, so a whole run - discovery, grouping, the rules, the
snapshot and every artifact - happens here against replayed captures with no
switch involved (0010). What these tests are really checking is the part that
only the CLI decides: which files get written, what the exit code says, and that
`--anonymize` writes nothing it promised not to.
"""

from __future__ import annotations

import importlib.util
import json
from collections.abc import Callable
from pathlib import Path

import pytest
from conftest import Estate

from netmapper import cli
from netmapper.cli import main
from netmapper.model import Device, Plan, Status
from netmapper.store import RunStore

LAB = {
    "10.99.0.11": "fe-9.4-gns3-lab6-fe-01",
    "10.99.0.12": "fe-9.4-gns3-lab6-fe-02",
    "10.99.0.13": "fe-9.4-gns3-lab6-fe-03",
    "10.99.0.14": "fe-9.4-gns3-lab6-fe-04",
}
SEED = "10.99.0.11"
BuildEstate = Callable[..., Estate]


@pytest.fixture
def lab(estate: BuildEstate) -> Estate:
    return estate(dict(LAB))


@pytest.fixture
def plans(tmp_path: Path) -> Path:
    return tmp_path / "plans"


@pytest.fixture(autouse=True)
def empty_config(tmp_path: Path) -> Path:
    """An empty netmapper.toml, so a real one in the developer's home is not read."""
    path = tmp_path / "netmapper.toml"
    path.write_text("")
    return path


def run(args: list[str], plans: Path, dialler: Estate | None = None) -> int:
    """`netmapper <args>`, with the run store and the config both in tmp_path."""
    config = plans.parent / "netmapper.toml"
    return main([*args, "--out", str(plans), "--config", str(config)], dialler=dialler)


def estate_of(folders: dict[str, str]) -> Estate:
    """A fresh estate of the same captures: the switches, the next time you dial."""
    return Estate(folders=dict(folders))


def files(plans: Path, pattern: str) -> list[Path]:
    return sorted(plans.rglob(pattern))


# ------------------------------------------------------------------------ plan


def test_plan_writes_a_snapshot_and_the_two_artifacts(lab: Estate, plans: Path) -> None:
    """The default output: the whole plan, one page to read, one file to edit."""
    code = run(["plan", SEED], plans, lab)

    assert files(plans, "run.json")
    assert [p.name.split("-")[1] for p in files(plans, "*.html")] == ["all"]
    assert len(files(plans, "*.drawio")) == 1
    assert code == 1  # the lab has an SMLT with no vIST, which is critical


def test_plan_writes_one_svg_per_layer_when_asked(lab: Estate, plans: Path) -> None:
    run(["plan", SEED, "--svg"], plans, lab)
    keys = {p.stem.split("-all-")[1].split("-2")[0] for p in files(plans, "*.svg")}
    assert keys == {"physical", "fabric", "routing", "inventory"}


def test_plan_keeps_the_routes_only_when_asked_and_writes_a_compact_file(
    lab: Estate, plans: Path
) -> None:
    """The default snapshot is a summary; `--with-routes` is the verbose one (0027).

    Both forms are checked here rather than in the platform tests, because what
    the flag is for is the size of the file somebody ends up holding.
    """
    run(["plan", SEED], plans, lab)
    summary = json.loads(files(plans, "run.json")[0].read_text())
    kept = [vrf for device in summary["devices"] for vrf in device["vrfs"] if vrf["routes"]]
    assert kept == []
    assert "\n  " in files(plans, "run.json")[0].read_text()  # indented, for reading

    run(["plan", SEED, "--with-routes"], plans, lab)
    verbose = sorted(files(plans, "run.json"))[-1]
    document = json.loads(verbose.read_text())
    routes = {
        route["prefix"]
        for device in document["devices"]
        for vrf in device["vrfs"]
        for route in vrf["routes"]
    }
    assert "10.100.4.0/24" in routes  # the lab's L3 VSN, from the real capture
    assert "\n  " not in verbose.read_text()  # compact: indenting it is 3x the bytes


def test_a_kept_route_keeps_the_next_hop_the_switch_printed(lab: Estate, plans: Path) -> None:
    """Including a local route's own address, which is what makes an empty `via` mean
    one thing only - this node cannot forward it."""
    run(["plan", SEED, "--with-routes"], plans, lab)
    document = json.loads(files(plans, "run.json")[0].read_text())
    grt = [
        vrf
        for device in document["devices"]
        for vrf in device["vrfs"]
        if vrf["name"] == "GlobalRouter" and vrf["routes"]
    ]
    local = [r for vrf in grt for r in vrf["routes"] if r["prefix"].startswith("10.10.10.")]
    assert local
    assert all(route["via"] for route in local)


def test_plan_says_what_it_will_do_before_it_does_it(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The fear about a tool that logs in to things is "how long, and how far".

    Both answers are numbers the run already knows, so it prints them unasked,
    on stderr, before the first session (0028) - and then says what it is doing
    while it does it, because silence and a hang look the same.
    """
    run(["plan", SEED, "--depth", "3"], plans, lab)
    printed = capsys.readouterr().err
    assert "at most 200 sessions" in printed
    assert "4 at a time" in printed
    assert "nothing more than 3 hop(s) out, the fabric included" in printed
    assert "the LLDP crawl stops 2 hop(s) out" in printed
    # The two limits interact, and the looser of them is a lie about what the
    # run will do: say which one is actually doing the work (0036).
    assert "--depth 3 is not the binding limit here: --expand-hops 2 is" in printed
    assert "wave 1: 1 to read" in printed
    assert "read 4 of 4 devices in 4 session(s)" in printed


def test_plan_writes_a_set_per_site_only_when_asked(lab: Estate, plans: Path) -> None:
    """A dozen sites times four layers is a folder nobody opens, so: a flag."""
    run(["plan", SEED, "--per-site"], plans, lab)
    names = {p.name.split("-")[1] for p in files(plans, "*.html")}
    assert names > {"all"}


def test_plan_can_write_its_artifacts_somewhere_else(
    lab: Estate, plans: Path, tmp_path: Path
) -> None:
    """The share folder is not the run store: 0019 expects these files to travel."""
    share = tmp_path / "share"
    run(["plan", SEED, "--out-dir", str(share)], plans, lab)
    assert len(sorted(share.glob("*.html"))) == 1
    assert files(plans, "run.json")  # the snapshot still lands in the store


def test_plan_with_no_seed_anywhere_says_so(plans: Path, lab: Estate) -> None:
    assert run(["plan"], plans, lab) == 2


def test_an_unreadable_estate_still_produces_a_plan(estate: BuildEstate, plans: Path) -> None:
    """0005 and 0006, through the CLI: one login is a plan, three failures and all."""
    only_the_seed = estate(dict(LAB), down=set(list(LAB)[1:]))
    run(["plan", SEED], plans, only_the_seed)
    page = files(plans, "*.html")[0].read_text()
    assert "fe-04" in page  # named by the seed's IS-IS database, never dialled


# ------------------------------------------------------------------- anonymise


def test_anonymize_keeps_the_names_out_of_the_artifacts(lab: Estate, plans: Path) -> None:
    """0019: nothing recognisable reaches a file somebody may mail on.

    The real run stays where it was, which is what `drift` compares against.
    """
    run(["plan", SEED], plans, lab)
    run(["anonymize", "--svg"], plans)
    copy = sorted(plans.iterdir())[-1]
    for path in [*copy.glob("*.html"), *copy.glob("*.svg"), *copy.glob("*.drawio")]:
        text = path.read_text()
        assert "fe-01" not in text
        assert "10.99.0.11" not in text
    assert "fe-01" in files(plans, "run.json")[0].read_text()  # the original is intact


def test_anonymize_still_draws_every_device(lab: Estate, plans: Path) -> None:
    """A pseudonym is a different name, not a missing one.

    The anonymised copy has new ids and new site labels, so it has to be grouped
    again before it is drawn - get that wrong and the file is a legend with an
    empty page under it, which is a thing that is easy not to notice.
    """
    run(["plan", SEED], plans, lab)
    run(["anonymize"], plans)
    page = sorted(plans.glob("*/*.html"))[-1].read_text()
    assert page.count('class="node"') == 4


def test_two_plans_in_the_same_second_are_two_runs(estate: BuildEstate, plans: Path) -> None:
    """The earlier one is what the next drift compares against: do not clobber it."""
    run(["plan", SEED], plans, estate(dict(LAB)))
    run(["plan", SEED], plans, estate(dict(LAB)))
    assert len(files(plans, "run.json")) == 2


# -------------------------------------------------------------- runs/show/drift


def test_runs_lists_what_has_been_stored(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(["plan", SEED], plans, lab)
    capsys.readouterr()
    assert run(["runs"], plans) == 0
    assert "latest:" in capsys.readouterr().out


def test_show_names_one_device_in_detail(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(["plan", SEED], plans, lab)
    capsys.readouterr()
    assert run(["show", "fe-02"], plans) == 0
    out = capsys.readouterr().out
    assert "fe-02" in out
    assert "why it is on the plan" in out


def test_show_a_device_that_is_not_there(lab: Estate, plans: Path) -> None:
    run(["plan", SEED], plans, lab)
    assert run(["show", "nothing-like-this"], plans) == 2


def test_drift_needs_something_to_compare_against(lab: Estate, plans: Path) -> None:
    run(["plan", SEED], plans, lab)
    assert run(["drift"], plans) == 2


def test_drift_reports_the_cables_that_appeared(
    estate: BuildEstate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same lab before and after three cables went in - two real captures."""
    before = {host: folder.replace("lab6", "lab2") for host, folder in LAB.items()}
    run(["plan", SEED], plans, estate(before))
    run(["plan", SEED], plans, estate(dict(LAB)))
    capsys.readouterr()

    assert run(["drift"], plans) == 1
    out = capsys.readouterr().out
    assert "link-new" in out
    assert "link-gone" not in out  # a renamed device is not a lost cable


def test_a_narrow_manual_run_does_not_become_the_next_baseline(
    estate: BuildEstate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The failure this phase exists for, driven end to end.

    Two sweeps with a one-login look between them. Without the baseline rules
    the third run is compared against the second, and drift reports the whole
    estate as having vanished and come back.
    """
    before = {host: folder.replace("lab6", "lab2") for host, folder in LAB.items()}
    run(["plan", SEED], plans, estate(before))
    run(["plan", SEED, "--scope", "seed"], plans, estate(dict(LAB)))
    run(["plan", SEED], plans, estate(dict(LAB)))
    capsys.readouterr()

    assert run(["drift"], plans) == 1
    out = capsys.readouterr().out

    assert "skipped" in out
    assert "it was run with different limits" in out
    assert "device-gone" not in out  # nothing vanished; the narrow run was passed over
    assert "link-new" in out  # and the real change is still reported


def test_drift_can_be_told_to_compare_a_run_it_would_have_skipped(
    estate: BuildEstate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--against` is somebody saying which two plans they mean. It is obeyed."""
    before = {host: folder.replace("lab6", "lab2") for host, folder in LAB.items()}
    run(["plan", SEED], plans, estate(before))
    run(["plan", SEED, "--scope", "seed"], plans, estate(dict(LAB)))
    runs = RunStore(plans).list_runs()
    capsys.readouterr()

    assert run(["drift", "--run", runs[1], "--against", runs[0]], plans) == 1
    assert "skipped" not in capsys.readouterr().out


def test_drift_says_what_it_passed_over_when_nothing_is_comparable(
    estate: BuildEstate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """ "There is one run" and "none of nine asked your question" differ."""
    run(["plan", SEED, "--scope", "seed"], plans, estate(dict(LAB)))
    run(["plan", SEED], plans, estate(dict(LAB)))
    capsys.readouterr()

    assert run(["drift"], plans) == 2
    err = capsys.readouterr().err
    assert "no earlier run can be compared" in err
    assert "--against" in err
    assert "different limits" in err


def test_a_run_records_the_limits_it_ran_with(lab: Estate, plans: Path) -> None:
    """Whatever the caller passed, the run's own account comes from the options."""
    run(["plan", SEED, "--depth", "1", "--scheduled", "--label", "nightly"], plans, lab)
    info = RunStore(plans).load_info(RunStore(plans).list_runs()[-1])

    assert info.bounds.max_hops == 1
    assert info.trigger == "scheduled"
    assert info.label == "nightly"


# -------------------------------------------------------------- without a layer


def test_a_live_command_without_the_session_layer_says_what_to_install(plans: Path) -> None:
    """0024: netmapper writes no SSH of its own, and says so in one sentence."""
    if importlib.util.find_spec("fabric_weft.session") is not None:  # pragma: no cover
        pytest.skip("the session layer is installed, so this path dials for real")
    assert run(["plan", SEED, "--no-prompt"], plans) == 2


def test_show_with_no_device_is_the_whole_plan(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The one-screen answer: every site, every device, the findings underneath."""
    run(["plan", SEED], plans, lab)
    capsys.readouterr()
    assert run(["show"], plans) == 0
    out = capsys.readouterr().out
    assert "fe-01" in out
    assert "fe-04" in out
    assert "findings, worst first" in out


# ------------------------------------------------------------------------ find


def test_find_follows_the_stored_plan_to_a_live_switch(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """0007 and 0022: the plan holds no MAC, so `find` dials for the answer.

    That is the whole shape of the command - read the snapshot, log in to the
    two or three switches the FDB points at, print where the thing is - and the
    one assertion worth making about it is that it never sweeps the estate.
    """
    run(["plan", SEED], plans, lab)
    lab.sessions.clear()
    capsys.readouterr()

    code = run(["find", "0c:e7:42:7f:01:01", "--no-dns"], plans, lab)
    out = capsys.readouterr().out
    assert code == 0
    assert "fe-02" in out
    assert len(lab.dialled) <= 3


def test_find_says_where_it_looked_when_it_finds_nothing(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    run(["plan", SEED], plans, lab)
    capsys.readouterr()
    assert run(["find", "00:11:22:33:44:55", "--no-dns"], plans, lab) == 1
    assert "not found" in capsys.readouterr().out


# ------------------------------------------------------- knowing what it will do


def test_a_dry_run_lists_what_it_would_dial_and_writes_nothing(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One session, then the list. The whole point is that narrowing and trying
    again costs one login, so the scope can be settled before anything sweeps
    (0036).
    """
    code = run(["plan", SEED, "--dry-run"], plans, lab)
    printed = capsys.readouterr()
    assert code == 0
    assert "a real run would log in to 3 device(s) next" in printed.out
    assert "because a fabric member" in printed.out
    assert "no files were written" in printed.out
    assert not files(plans, "run.json")


def test_scope_seed_opens_exactly_one_session(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--scope seed` is a map of where you are for the price of one login: the
    roster names every fabric member, and none of them is dialled (0036).
    """
    run(["plan", SEED, "--scope", "seed"], plans, lab)
    printed = capsys.readouterr()
    assert "read 1 of 4 devices in 1 session(s)" in printed.err
    assert "the seed and nothing else" in printed.err


def test_depth_zero_still_names_the_fabric(lab: Estate, plans: Path) -> None:
    run(["plan", SEED, "--depth", "0"], plans, lab)
    plan = _latest(plans)
    assert len(plan.devices) == 4
    assert sum(1 for d in plan.devices.values() if d.status is Status.READ) == 1


def test_a_time_budget_stops_the_run_and_keeps_the_plan(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A budget of nothing stops after the first wave, and what was read is
    still a plan - it says on itself that there is less of it (0036).
    """
    run(["plan", SEED, "--for", "0.001s"], plans, lab)
    plan = _latest(plans)
    assert "time budget" in plan.run.stopped
    assert not plan.run.complete
    assert any(finding.rule == "run-stopped" for finding in plan.findings)


def test_a_bad_time_budget_is_a_one_line_error(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(["plan", SEED, "--for", "soon"], plans, lab) == 2
    assert "not a length of time: 'soon'" in capsys.readouterr().err


def _latest(plans: Path) -> Plan:
    return RunStore(plans).load("latest")


def test_a_stored_run_can_be_anonymised_afterwards(
    lab: Estate, plans: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The plan worth sharing is usually one that was taken days ago for another
    reason, so the decision to pseudonymise cannot only be available before the
    sweep. Both runs survive; the mapping back is written nowhere (0038).
    """
    run(["plan", SEED], plans, lab)
    real = _latest(plans)
    capsys.readouterr()

    assert run(["anonymize"], plans) == 0
    printed = capsys.readouterr().out
    assert "the mapping back to the real names was not written anywhere" in printed

    copy = _latest(plans)
    assert copy.run.run_id != real.run.run_id
    assert copy.run.anonymized
    assert len(copy.devices) == len(real.devices)
    assert len(copy.links) == len(real.links)
    real_names = {device.name for device in real.devices.values() if device.name}
    assert not real_names & {device.name for device in copy.devices.values()}
    assert len(files(plans, "run.json")) == 2


# ---------------------------------------------------------- asking before a wave


def _wave(count: int) -> list[Device]:
    return [Device(id=f"d{i}", name=f"sw-{i:02d}") for i in range(count)]


def test_the_wave_prompt_takes_yes_no_all_and_list(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`a` is the one that matters: a sweep somebody trusts should not have to
    be agreed to eleven times (0036).
    """
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    answers = iter(["y", "l", "n", "a"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))

    ask = cli._asker()
    assert ask(2, _wave(3), 0) is True  # y
    assert ask(3, _wave(2), 0) is False  # l lists them, then n
    assert "sw-00" in capsys.readouterr().err
    assert ask(4, _wave(9), 0) is True  # a
    assert ask(5, _wave(90), 0) is True  # and never asks again
    assert list(answers) == []


def test_nobody_is_asked_when_nobody_is_watching(monkeypatch: pytest.MonkeyPatch) -> None:
    """A piped run must never block on a question nobody can see (0036)."""
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    monkeypatch.setattr(
        "builtins.input", lambda _: pytest.fail("a run with no terminal must not ask")
    )
    assert cli._asker()(2, _wave(3), 0) is True


def test_an_estimate_is_only_offered_when_it_is_worth_saying(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "y")
    cli._asker()(2, _wave(3), 95)
    assert "about 1m 35s" in capsys.readouterr().err


def test_continue_carries_on_from_the_last_run(lab: Estate, plans: Path) -> None:
    """`--continue` with no value means the latest, which is what somebody who
    has just pressed ctrl-c wants to type (0043).
    """
    run(["plan", SEED, "--scope", "seed"], plans, lab)
    run(["plan", "--continue", "--depth", "3"], plans, estate_of(LAB))
    latest = sorted(plans.iterdir())[-1]
    stored = json.loads((latest / "run.json").read_text())
    assert stored["run"]["continued_from"] == sorted(p.name for p in plans.iterdir())[0]
    assert len([d for d in stored["devices"] if d["status"] == "read"]) == 4


def test_continue_does_not_overwrite_the_run_it_came_from(lab: Estate, plans: Path) -> None:
    """Drift compares one run against the one before it, so a continue that
    replaced its own starting point would destroy the history it needs.
    """
    run(["plan", SEED, "--scope", "seed"], plans, lab)
    first = sorted(plans.iterdir())[0]
    before = (first / "run.json").read_text()

    run(["plan", "--continue"], plans, estate_of(LAB))
    assert (first / "run.json").read_text() == before
    assert len(list(plans.iterdir())) == 2


def test_continue_refuses_a_different_seed(lab: Estate, plans: Path) -> None:
    """A plan is a walk out from one switch. Continuing it from somewhere else
    is a new run wearing the old one's name, and the devices would be merged
    with hop counts measured from a point they were never measured from.
    """
    run(["plan", SEED, "--scope", "seed"], plans, lab)
    assert run(["plan", "10.99.0.14", "--continue"], plans, estate_of(LAB)) == 2


def test_continue_with_no_stored_run_says_so(plans: Path) -> None:
    assert run(["plan", "--continue"], plans, estate_of(LAB)) == 2
