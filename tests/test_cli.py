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

from netmapper.cli import main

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
    run(["plan", SEED, "--fabric-engine-only", "--depth", "3"], plans, lab)
    printed = capsys.readouterr().err
    assert "at most 200 sessions" in printed
    assert "4 at a time" in printed
    assert "nothing more than 3 hop(s) out" in printed
    assert "LLDP expansion stops 2 hop(s) out" in printed
    assert "Fabric Engine only" in printed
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
    """0019: the pseudonymous copy is what gets rendered, the real one is stored."""
    run(["plan", SEED, "--anonymize", "--svg"], plans, lab)
    for path in [*files(plans, "*.html"), *files(plans, "*.svg"), *files(plans, "*.drawio")]:
        text = path.read_text()
        assert "fe-01" not in text
        assert "10.99.0.11" not in text
    assert "fe-01" in files(plans, "run.json")[0].read_text()  # drift needs the real one


def test_anonymize_still_draws_every_device(lab: Estate, plans: Path) -> None:
    """A pseudonym is a different name, not a missing one.

    The anonymised copy has new ids and new site labels, so it has to be grouped
    again before it is drawn - get that wrong and the file is a legend with an
    empty page under it, which is a thing that is easy not to notice.
    """
    run(["plan", SEED, "--anonymize"], plans, lab)
    page = files(plans, "*.html")[0].read_text()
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
