"""The command catalogue: what netmapper sends, and who may change it (0035).

The thing worth testing here is not TOML parsing. It is the three promises the
file makes: a command somebody wrote in it reaches the wire, a label netmapper
does not parse is an error rather than a wasted round trip, and nothing in the
file can turn this tool into one that writes.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from conftest import Estate

from netmapper.cli import main
from netmapper.collect import Discovery
from netmapper.commands import (
    VERBS,
    Catalogue,
    CommandError,
    Defaults,
    check,
    defaults_of,
    every_default,
    load,
)
from netmapper.platforms import PLATFORMS, platforms
from netmapper.platforms.fabric_engine import DEFAULTS as FABRIC_ENGINE
from netmapper.scope import Options

SEED = "10.99.0.11"
LAB = {
    "10.99.0.11": "fe-9.4-gns3-lab6-fe-01",
    "10.99.0.12": "fe-9.4-gns3-lab6-fe-02",
    "10.99.0.13": "fe-9.4-gns3-lab6-fe-03",
    "10.99.0.14": "fe-9.4-gns3-lab6-fe-04",
}
KNOWN = defaults_of(PLATFORMS)


@pytest.fixture
def lab(estate: object) -> Estate:
    return estate(dict(LAB))  # type: ignore[operator, no-any-return]


def _file(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "commands.toml"
    path.write_text(body)
    return path


# ------------------------------------------------------------------ the guard


@pytest.mark.parametrize(("name", "command"), every_default(KNOWN))
def test_every_command_this_repository_ships_is_a_read(name: str, command: str) -> None:
    """The same guard the file is held to, applied to the defaults.

    A read-only tool is a claim about every command in it, not only the ones a
    person could have typed - and a guard that has never seen the real commands
    is a guard nobody has checked.
    """
    assert check(command, where=name)


@pytest.mark.parametrize(
    "command",
    [
        "configure terminal",
        "set interface ge-0/0/0 disable",
        "clear counters",
        "reload",
        "show mlt; configure terminal",
        "show mlt && reload",
        "show mlt\nreload",
        "show `reload`",
        "show $(reload)",
        "   ",
    ],
)
def test_nothing_that_is_not_a_read_gets_through(command: str) -> None:
    with pytest.raises(CommandError):
        check(command)


def test_the_verbs_are_the_whole_allowance() -> None:
    """`show` for everything netmapper reads today, `display` so that a Comware
    or VRP box is a parser and a file rather than a change to the guard (0035).
    """
    assert set(VERBS) == {"show", "display"}


# ------------------------------------------------------------------- the file


def test_a_command_from_the_file_is_the_one_that_reaches_the_wire(
    lab: Estate, tmp_path: Path
) -> None:
    """The whole point. Nothing else in here matters if this does not hold."""
    path = _file(
        tmp_path,
        '[fabric_engine.steps]\nlldp = "show lldp neighbor summary"\n',
    )
    catalogue = load(path, known=KNOWN)
    Discovery(lab, platforms=platforms(catalogue), options=Options(expand_hops=0)).run(SEED)

    sent = lab.commands_to(SEED)
    assert "show lldp neighbor summary" in sent
    assert "show lldp neighbor" not in sent


def test_a_release_block_only_applies_to_the_releases_it_names(lab: Estate, tmp_path: Path) -> None:
    """The reason the file is per release at all: this estate spans firmware.

    The lab runs 9.4.0.0, so the `9.*` block is in force and the `8.*` one is
    not - and the release comes from the box's own `show sys-info`, which is why
    identity is read before the rest of the commands are even chosen.
    """
    path = _file(
        tmp_path,
        '[fabric_engine.release."8.*"]\nlacp = "show lacp interface eight"\n\n'
        '[fabric_engine.release."9.*"]\nlacp = "show lacp interface nine"\n',
    )
    catalogue = load(path, known=KNOWN)
    Discovery(lab, platforms=platforms(catalogue), options=Options(expand_hops=0)).run(SEED)

    sent = lab.commands_to(SEED)
    assert "show lacp interface nine" in sent
    assert "show lacp interface eight" not in sent


def test_the_first_matching_release_block_wins(tmp_path: Path) -> None:
    """Written order is the tie-break, so a specific pattern can precede a broad
    one without the broad one having to be rewritten.
    """
    path = _file(
        tmp_path,
        '[fabric_engine.release."9.4*"]\nmlt = "show mlt specific"\n\n'
        '[fabric_engine.release."9.*"]\nmlt = "show mlt broad"\n',
    )
    catalogue = load(path, known=KNOWN)
    assert (
        catalogue.command("fabric_engine", FABRIC_ENGINE, "mlt", release="9.4.0.0")
        == "show mlt specific"
    )
    assert (
        catalogue.command("fabric_engine", FABRIC_ENGINE, "mlt", release="9.8.0.0")
        == "show mlt broad"
    )
    # and a box that never said what it runs gets the shipped command
    assert catalogue.command("fabric_engine", FABRIC_ENGINE, "mlt") == "show mlt"


def test_a_platform_wide_override_is_the_floor_a_release_block_sits_on(tmp_path: Path) -> None:
    path = _file(
        tmp_path,
        '[fabric_engine.steps]\nmlt = "show mlt everywhere"\nlldp = "show lldp mine"\n\n'
        '[fabric_engine.release."9.*"]\nmlt = "show mlt on nine"\n',
    )
    catalogue = load(path, known=KNOWN)
    at_nine = dict(catalogue.steps("fabric_engine", FABRIC_ENGINE, "ports", release="9.4.0.0"))
    assert at_nine["mlt"] == "show mlt on nine"
    # the release block said nothing about lldp, so the platform-wide one holds
    everywhere = dict(
        catalogue.steps("fabric_engine", FABRIC_ENGINE, "neighbours", release="9.4.0.0")
    )
    assert everywhere["lldp"] == "show lldp mine"


def test_the_probe_can_be_corrected_too(tmp_path: Path) -> None:
    """The one command that runs before anything is known about a box (0032).

    A family whose probe is wrong is a family netmapper cannot recognise at all,
    which makes this the command most worth being able to fix without a release.
    """
    path = _file(tmp_path, '[junos]\nprobe = "show version brief"\n')
    catalogue = load(path, known=KNOWN)
    junos = next(p for p in platforms(catalogue) if p.key == "junos")
    assert junos.probe == "show version brief"
    assert next(p for p in platforms(catalogue) if p.key == "boss").probe == "show sys-info"


def test_the_order_of_the_commands_is_not_the_files_business(tmp_path: Path) -> None:
    """A file says what to send, never in what sequence: identity has to go
    first for the release to be known, and the fabric-wide tables last.
    """
    path = _file(tmp_path, '[fabric_engine.steps]\nsys_info = "show sys-info verbose"\n')
    catalogue = load(path, known=KNOWN)
    labels = [label for label, _ in catalogue.steps("fabric_engine", FABRIC_ENGINE)]
    assert labels == list(FABRIC_ENGINE.labels)


def test_no_file_anywhere_means_the_shipped_commands() -> None:
    catalogue = Catalogue()
    assert catalogue.command("fabric_engine", FABRIC_ENGINE, "lldp") == "show lldp neighbor"
    assert catalogue.probe("fabric_engine", FABRIC_ENGINE) == "show sys-info"
    assert catalogue.source is None


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ('[cisco.steps]\nlldp = "show lldp"\n', "not a platform netmapper reads"),
        ('[fabric_engine.steps]\nlldpp = "show lldp"\n', "does not read on this platform"),
        ("[fabric_engine.steps]\nlldp = 7\n", "must be a string"),
        ('[fabric_engine]\nstep = { lldp = "show lldp" }\n', "has step"),
        ('[fabric_engine]\nprobe = "configure terminal"\n', "only ever reads"),
        ('[fabric_engine.steps]\nlldp = "configure terminal"\n', "only ever reads"),
        ('[fabric_engine.release."9.\\\\"]\nlldp = "show lldp"\n', "backslash"),
        ('[fabric_engine.release."9.*"]\nnope = "show lldp"\n', "does not read"),
        ("fabric_engine = 7\n", "must be a table"),
        ('[fabric_engine]\nrelease = "9.*"\n', "keyed by a release pattern"),
    ],
)
def test_a_file_that_cannot_be_followed_says_which_file_and_why(
    tmp_path: Path, body: str, expected: str
) -> None:
    """A command somebody believes is in force and is not is worse than no file."""
    path = _file(tmp_path, body)
    with pytest.raises(CommandError) as raised:
        load(path, known=KNOWN)
    assert expected in str(raised.value)
    assert str(path) in str(raised.value) or "fabric_engine" in str(raised.value)


def test_a_named_file_that_is_not_there_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(CommandError):
        load(tmp_path / "nowhere.toml", known=KNOWN)


# ------------------------------------------------------------- what find sends


def test_find_sends_the_volatile_table_commands_from_the_file(tmp_path: Path) -> None:
    """`find` reads the MAC and ARP tables live (0008, 0022), and those are
    commands like any other: in the catalogue, in the file.
    """
    path = _file(tmp_path, '[fabric_engine.steps]\narp = "show ip arp summary"\n')
    catalogue = load(path, known=KNOWN)
    assert (
        catalogue.command("fabric_engine", FABRIC_ENGINE, "arp", release="")
        == "show ip arp summary"
    )


# -------------------------------------------------------------- the dump


def test_the_dump_is_a_file_you_can_keep(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`netmapper commands` prints valid TOML that loads back as itself, so
    "dump it, edit one line, keep it" is a workflow and not a suggestion.
    """
    assert main(["commands"]) == 0
    printed = capsys.readouterr().out
    path = _file(tmp_path, printed)
    catalogue = load(path, known=KNOWN)

    for platform, defaults in KNOWN.items():
        for label in defaults.labels:
            assert catalogue.command(platform, defaults, label) == defaults.command(label)


def test_the_dump_marks_what_came_from_your_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = _file(tmp_path, '[fabric_engine.steps]\nlldp = "show lldp neighbor summary"\n')
    assert main(["commands", "--commands", str(path)]) == 0
    printed = capsys.readouterr().out
    assert 'lldp = "show lldp neighbor summary"  # from your file' in printed
    assert 'mlt = "show mlt"\n' in printed


def test_a_bad_commands_file_stops_the_command_rather_than_a_session(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Read before anything is dialled: a typo is an error before a login."""
    path = _file(tmp_path, '[fabric_engine.steps]\nlldpp = "show lldp"\n')
    assert main(["commands", "--commands", str(path)]) == 2
    assert "does not read on this platform" in capsys.readouterr().err


# ---------------------------------------------------------------- the defaults


def test_every_platform_declares_what_it_sends() -> None:
    """`Defaults` is on the protocol, so a fourth platform cannot arrive without
    its commands being in the catalogue and therefore in the file (0035).
    """
    for platform in PLATFORMS:
        assert isinstance(platform.defaults, Defaults)
        assert platform.defaults.probe
        assert platform.defaults.labels


def test_a_label_belongs_to_exactly_one_group() -> None:
    """Groups decide when a command is sent, labels decide what parses it. A
    label in two groups would be a command sent twice.
    """
    for platform, defaults in KNOWN.items():
        labels = defaults.labels
        assert len(labels) == len(set(labels)), platform
