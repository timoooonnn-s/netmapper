"""The parts everything else stands on: the model, the store, config, grouping,
the layout, the graph and the offline vendor table.

None of these need a switch or a capture. They are small enough that the tests
are mostly about the promises the rest of the code makes on their behalf - a
stored plan comes back the same, a layout is identical run to run, and a config
file never carries a password.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from netmapper import oui
from netmapper.config import ConfigError, credentials, load
from netmapper.graph import Graph
from netmapper.layout import arrange
from netmapper.model import (
    Device,
    Evidence,
    Link,
    Plan,
    Role,
    RunInfo,
    Source,
    Status,
    normalize_mac,
    plan_from_jsonable,
    plan_to_jsonable,
    short_name,
)
from netmapper.site import SitePattern, SiteRules, place, regroup
from netmapper.store import RunStore, StoreError, safe_name


def _device(device_id: str, name: str, **kwargs: object) -> Device:
    return Device(id=device_id, name=name, status=Status.READ, **kwargs)  # type: ignore[arg-type]


def _plan(*devices: Device, links: list[Link] | None = None) -> Plan:
    return Plan(
        run=RunInfo(run_id="2026-01-01T00-00-00", started="", seed="s"),
        devices={device.id: device for device in devices},
        links=links or [],
    )


# ----------------------------------------------------------------------- model


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("00:1b:4f:12:34:56", "00:1b:4f:12:34:56"),
        ("001B.4F12.3456", "00:1b:4f:12:34:56"),
        ("00-1b-4f-12-34-56", "00:1b:4f:12:34:56"),
        ("nonsense", ""),
        (None, ""),
    ],
)
def test_a_mac_has_one_spelling(raw: str | None, expected: str) -> None:
    """Three vendors write a MAC three ways and all of them have to match."""
    assert normalize_mac(raw) == expected


def test_a_name_is_its_short_form() -> None:
    assert short_name("GX-11-S72-P1.example.net") == "gx-11-s72-p1"
    assert short_name(None) == ""


def test_a_plan_survives_the_round_trip(tmp_path: Path) -> None:
    """The snapshot is the only thing `find` and drift have. It has to come back."""
    plan = _plan(
        _device("a", "sw-a", role=Role.BEB, evidence=[Evidence(source=Source.PING, detail="x")]),
        _device("b", "sw-b"),
        links=[Link(a="a", b="b", a_port="1/1", b_port="1/2", sources=(Source.ISIS,))],
    )
    again = plan_from_jsonable(plan_to_jsonable(plan))
    assert plan_to_jsonable(again) == plan_to_jsonable(plan)
    assert again.devices["a"].role is Role.BEB
    assert again.links[0].sources == (Source.ISIS,)


def test_a_device_is_found_by_any_of_the_names_it_has() -> None:
    plan = _plan(_device("0c52.cf92.0084", "gx-11-s72-p1", mgmt_address="10.0.0.1"))
    for reference in ("gx-11-s72-p1", "GX-11-S72-P1.example.net", "10.0.0.1", "0c52.cf92.0084"):
        assert plan.find_device(reference) is not None
    assert plan.find_device("nothing") is None


def test_a_link_knows_which_end_is_which() -> None:
    link = Link(a="a", b="b", a_port="1/1", b_port="2/2")
    assert link.port_on("b") == "2/2"
    assert link.other_end("a") == "b"
    assert link.ends() == frozenset({"a", "b"})


def test_a_link_from_one_side_only_says_so() -> None:
    """Half a link is a finding, not a fact (0005)."""
    assert Link(a="a", b="b", reported_by=("a",)).one_sided
    assert not Link(a="a", b="b", reported_by=("a", "b")).one_sided


# ----------------------------------------------------------------------- store


def test_the_store_keeps_runs_apart_and_finds_the_latest(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    for run_id in ("2026-01-01T00-00-00", "2026-02-01T00-00-00"):
        plan = _plan(_device("a", "sw-a"))
        plan.run.run_id = run_id
        store.save(plan)

    assert store.list_runs() == ["2026-01-01T00-00-00", "2026-02-01T00-00-00"]
    assert store.load().run.run_id == "2026-02-01T00-00-00"
    assert store.load("2026-01").run.run_id == "2026-01-01T00-00-00"
    previous = store.previous_to("2026-02-01T00-00-00")
    assert previous is not None
    assert previous.run.run_id == "2026-01-01T00-00-00"


def test_an_empty_store_says_so_rather_than_failing_oddly(tmp_path: Path) -> None:
    with pytest.raises(StoreError):
        RunStore(tmp_path).load()


def test_a_site_name_is_safe_in_a_file_name() -> None:
    """These files land on a Windows share, where a colon is not a character."""
    assert safe_name("Frankfurt DC1 / core") == "frankfurt-dc1-core"
    assert safe_name("") == "all"


def test_a_second_run_in_the_same_second_gets_its_own_id(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    first = store.next_run_id()
    plan = _plan(_device("a", "sw-a"))
    plan.run.run_id = first
    store.save(plan)
    assert store.next_run_id() == f"{first}-2"


# ---------------------------------------------------------------------- config


def test_a_config_file_may_not_carry_a_password(tmp_path: Path) -> None:
    """0021, enforced rather than asked for: netmapper refuses to start."""
    path = tmp_path / "netmapper.toml"
    path.write_text('seed = "sw-1"\npassword = "hunter2"\n')
    with pytest.raises(ConfigError) as raised:
        load(path)
    assert "NETMAPPER_PASSWORD" in str(raised.value)


def test_a_typo_in_a_config_file_is_not_ignored(tmp_path: Path) -> None:
    """A silently ignored key is a setting somebody believes is in force."""
    path = tmp_path / "netmapper.toml"
    path.write_text("worker = 8\n")
    with pytest.raises(ConfigError):
        load(path)


def test_a_config_file_becomes_discovery_options(tmp_path: Path) -> None:
    path = tmp_path / "netmapper.toml"
    path.write_text(
        'seed = "gx-11-s72-p1"\nworkers = 6\npace = 0.5\n\n'
        '[[site]]\nname = "Frankfurt DC1"\npatterns = ["gx-11-*"]\n'
    )
    config = load(path)
    options = config.options(areas=["49.0001"])
    assert config.seed == "gx-11-s72-p1"
    assert (options.workers, options.pace, options.areas) == (6, 0.5, ("49.0001",))
    assert options.site_rules.resolve(_device("a", "gx-11-s72-p1")) == "Frankfurt DC1"


def test_a_named_config_file_that_is_not_there_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ConfigError):
        load(tmp_path / "nowhere.toml")


def test_credentials_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("NETMAPPER_USER", "tsmith")
    monkeypatch.setenv("NETMAPPER_PASSWORD", "secret")
    who = credentials()
    assert who.username == "tsmith"
    assert "secret" not in repr(who)
    assert "secret" not in str(who)


def test_without_a_password_and_without_a_prompt_it_stops(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NETMAPPER_PASSWORD", raising=False)
    with pytest.raises(ConfigError):
        credentials("tsmith", ask=False)


# ------------------------------------------------------------- site and layout


def test_a_site_comes_from_the_name_when_nothing_says_otherwise() -> None:
    rules = SiteRules()
    assert rules.resolve(_device("a", "gx-11-s72-p1")) == "gx-11"
    assert rules.resolve(_device("b", "labswitch")) == "labswitch"


def test_a_configured_pattern_wins_over_the_name() -> None:
    rules = SiteRules(patterns=(SitePattern(name="Lab", patterns=("fe-0*",)),))
    assert rules.resolve(_device("a", "fe-01")) == "Lab"


def test_grouping_splits_a_site_by_spb_area() -> None:
    placement = place(
        {
            "a": _device("a", "gx-11-s72-p1", area="49.0001"),
            "b": _device("b", "gx-11-s72-p2", area="49.0002"),
        }
    )
    assert [group.label for group in placement.groups] == ["gx-11 / 49.0001", "gx-11 / 49.0002"]


def test_regrouping_takes_the_site_the_device_already_carries() -> None:
    """What an anonymised plan is drawn by: new ids, new labels, same shape."""
    devices = {"a": _device("a", "sw-01", site="Site A"), "b": _device("b", "sw-02", site="Site A")}
    placement = regroup(devices)
    assert [group.label for group in placement.groups] == ["Site A"]
    assert placement.groups[0].members == ("a", "b")


def test_the_same_plan_lands_in_the_same_pixels() -> None:
    """Deterministic layout is a requirement: two plans only diff if they differ."""
    devices = {
        "a": _device("a", "gx-11-s72-p1", role=Role.BCB),
        "b": _device("b", "gx-11-s72-p2", role=Role.BEB),
        "c": _device("c", "gx-12-s01-p1", role=Role.ACCESS),
    }
    first = arrange(devices, place(devices))
    second = arrange(dict(reversed(list(devices.items()))), place(devices))
    assert first.boxes == second.boxes


def test_a_device_nobody_read_sits_at_the_bottom_of_its_group() -> None:
    devices = {
        "a": _device("a", "gx-11-s72-p1", role=Role.BCB),
        "b": Device(id="b", name="gx-11-s72-p2", status=Status.UNREACHABLE),
    }
    geometry = arrange(devices, place(devices))
    assert geometry.boxes["b"].y > geometry.boxes["a"].y


def test_a_vist_pair_is_drawn_side_by_side() -> None:
    devices = {
        "a": _device("a", "gx-11-zzz", role=Role.BCB, vist_peer="b"),
        "b": _device("b", "gx-11-aaa", role=Role.BCB, vist_peer="a"),
        "c": _device("c", "gx-11-mmm", role=Role.BCB),
    }
    geometry = arrange(devices, place(devices))
    pair = sorted((geometry.boxes["a"].x, geometry.boxes["b"].x))
    assert not pair[0] < geometry.boxes["c"].x < pair[1]


# ----------------------------------------------------------------------- graph


def test_components_are_what_is_actually_joined_up() -> None:
    graph = Graph.of(["a", "b", "c", "d"], [("a", "b"), ("c", "d")])
    assert sorted(len(part) for part in graph.components()) == [2, 2]
    assert not graph.connected()


def test_an_articulation_point_is_the_box_the_network_hangs_off() -> None:
    graph = Graph.of(["a", "b", "c"], [("a", "b"), ("b", "c")])
    assert graph.articulation_points() == ["b"]
    assert sorted(graph.bridges()) == [("a", "b"), ("b", "c")]


def test_a_ring_has_no_single_point_of_failure() -> None:
    graph = Graph.of(["a", "b", "c"], [("a", "b"), ("b", "c"), ("c", "a")])
    assert graph.articulation_points() == []
    assert graph.bridges() == []


# ------------------------------------------------------------------------- oui


def test_a_known_prefix_names_its_vendor() -> None:
    assert "Extreme" in oui.lookup("00:04:96:12:34:56").vendor


def test_an_unknown_prefix_stays_blank_rather_than_guessing() -> None:
    origin = oui.lookup("02:00:00:00:00:01")
    assert origin.vendor == ""
    assert origin.locally_administered


def test_nonsense_is_not_a_vendor() -> None:
    assert not oui.lookup("not a mac").known
