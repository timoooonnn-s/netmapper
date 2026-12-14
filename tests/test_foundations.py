"""The parts everything else stands on: the model, the store, config, grouping,
the layout, the graph and the offline vendor table.

None of these need a switch or a capture. They are small enough that the tests
are mostly about the promises the rest of the code makes on their behalf - a
stored plan comes back the same, a layout is identical run to run, and a config
file never carries a password.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from netmapper import collect, layout, oui, site
from netmapper.config import ConfigError, credentials, load
from netmapper.graph import Graph
from netmapper.layout import arrange
from netmapper.model import (
    Bounds,
    Device,
    Evidence,
    Link,
    Plan,
    Role,
    Route,
    RunInfo,
    Service,
    Source,
    Status,
    Vrf,
    normalize_mac,
    plan_from_jsonable,
    plan_to_jsonable,
    short_name,
)
from netmapper.names import DialRules, parse_patterns
from netmapper.scope import Options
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


def test_a_kept_route_survives_the_round_trip() -> None:
    """A verbose snapshot is read back by `find`, `show` and `drift` (0027)."""
    device = _device(
        "a",
        "sw-a",
        vrfs=[
            Vrf(
                name="blue",
                prefix_count=2,
                routes=[
                    Route(prefix="10.1.0.0/24", via=("fe-02", "fe-03")),
                    Route(prefix="10.2.0.0/24"),
                ],
            )
        ],
    )
    again = plan_from_jsonable(plan_to_jsonable(_plan(device)))
    routes = again.devices["a"].vrfs[0].routes
    assert isinstance(routes[0], Route)
    assert routes[0].via == ("fe-02", "fe-03")
    assert routes[1].via == ()


def test_a_snapshot_from_before_routes_existed_still_loads() -> None:
    """`_build` drops what it does not know and defaults what is not there."""
    raw = plan_to_jsonable(_plan(_device("a", "sw-a", vrfs=[Vrf(name="blue", prefix_count=2)])))
    for device in raw["devices"]:
        for vrf in device["vrfs"]:
            del vrf["routes"]
    again = plan_from_jsonable(raw)
    assert again.devices["a"].vrfs[0].routes == []


def test_a_service_survives_the_round_trip() -> None:
    """The rules read it out of a stored run, so it has to come back whole (0025)."""
    device = _device(
        "a",
        "sw-a",
        services=[
            Service(
                isid=20040,
                kind="CVLAN",
                name="ISID-20040",
                vlan_id=40,
                ports=("1/4", "1/5"),
                mlts=(20,),
            )
        ],
    )
    again = plan_from_jsonable(plan_to_jsonable(_plan(device)))
    service = again.devices["a"].services[0]
    assert isinstance(service, Service)
    assert (service.isid, service.vlan_id, service.kind) == (20040, 40, "CVLAN")
    assert service.ports == ("1/4", "1/5")
    assert service.mlts == (20,)
    assert service.attached


def test_a_service_with_nothing_in_it_says_so() -> None:
    assert not Service(isid=16777001, name="FAN-ISID").attached
    assert Service(isid=1, mlts=(20,)).attached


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
    baseline = store.baseline_for(store.load("2026-02-01T00-00-00"))
    assert baseline.plan is not None
    assert baseline.plan.run.run_id == "2026-01-01T00-00-00"
    assert baseline.skipped == ()


def test_an_empty_store_says_so_rather_than_failing_oddly(tmp_path: Path) -> None:
    with pytest.raises(StoreError):
        RunStore(tmp_path).load()


def test_the_store_names_the_runs_it_has_when_the_reference_is_wrong(tmp_path: Path) -> None:
    """A wrong run id is a typo, and the fix is the list of real ones."""
    store = RunStore(tmp_path)
    for run_id in ("2026-01-01T00-00-00", "2026-01-02T00-00-00"):
        plan = _plan(_device("a", "sw-a"))
        plan.run.run_id = run_id
        store.save(plan)

    with pytest.raises(StoreError) as raised:
        store.load("2026-03")
    assert "2026-01-01T00-00-00" in str(raised.value)

    with pytest.raises(StoreError) as ambiguous:
        store.resolve("2026-01")
    assert "matches 2 runs" in str(ambiguous.value)

    assert store.resolve("previous") == "2026-01-01T00-00-00"
    assert store.baseline_for(store.load("2026-01-01T00-00-00")).plan is None


def test_one_run_is_nothing_to_compare_against(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    plan = _plan(_device("a", "sw-a"))
    store.save(plan)
    with pytest.raises(StoreError) as raised:
        store.resolve("previous")
    assert "only one run" in str(raised.value)


def test_a_snapshot_that_cannot_be_read_says_which_file(tmp_path: Path) -> None:
    """Half a written file on a share is a real thing; a traceback is not an answer."""
    store = RunStore(tmp_path)
    plan = _plan(_device("a", "sw-a"))
    directory = store.save(plan)
    (directory / "run.json").write_text("{not json")
    with pytest.raises(StoreError) as raised:
        store.load()
    assert "run.json" in str(raised.value)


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


def test_a_password_is_asked_for_at_the_keyboard_and_never_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """0021: the prompt is the only other way in, and an empty answer is a stop."""
    monkeypatch.delenv("NETMAPPER_PASSWORD", raising=False)
    monkeypatch.setattr("netmapper.config.getpass.getpass", lambda prompt: "typed")
    assert credentials("tsmith").password == "typed"

    monkeypatch.setattr("netmapper.config.getpass.getpass", lambda prompt: "")
    with pytest.raises(ConfigError):
        credentials("tsmith")


def test_a_config_file_is_found_in_the_working_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`netmapper plan` in a directory with a netmapper.toml uses it, unasked."""
    (tmp_path / "netmapper.toml").write_text('seed = "sw-1"\n')
    monkeypatch.chdir(tmp_path)
    assert load().seed == "sw-1"


def test_no_config_file_anywhere_is_not_an_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("netmapper.config.USER_FILE", tmp_path / "nowhere.toml")
    assert load().seed == ""


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("seed = 7\n", "must be a string"),
        ("workers = 0\n", "whole number"),
        ("workers = true\n", "whole number"),
        ("pace = -1\n", "at least 0"),
        ('site = "Frankfurt"\n', "list of tables"),
        ('[[site]]\npatterns = ["gx-*"]\n', "needs a name"),
        ('[[site]]\nname = "F"\npatterns = "gx-*"\n', "list of strings"),
        ('seed = "sw-1"\nworkers = \n', "cannot read"),
    ],
)
def test_a_bad_config_file_says_what_is_wrong_with_it(
    tmp_path: Path, body: str, expected: str
) -> None:
    """The message is the point: the person has to be able to fix the file."""
    path = tmp_path / "netmapper.toml"
    path.write_text(body)
    with pytest.raises(ConfigError) as raised:
        load(path)
    assert expected in str(raised.value)


def test_the_command_line_wins_but_an_empty_value_does_not(tmp_path: Path) -> None:
    """`--workers 8` overrides the file; an unset flag leaves the file alone."""
    path = tmp_path / "netmapper.toml"
    path.write_text('seed = "sw-1"\nworkers = 6\n')
    config = load(path)
    assert config.with_overrides(workers=8, seed="").workers == 8
    assert config.with_overrides(workers=8, seed="").seed == "sw-1"
    assert config.with_overrides(workers=0).workers == 6


# ------------------------------------------------------------- site and layout


def test_a_site_comes_from_the_name_when_nothing_says_otherwise() -> None:
    rules = SiteRules()
    assert rules.resolve(_device("a", "gx-11-s72-p1")) == "gx-11"
    # A name with no site prefix in it places nothing: taking the whole name as
    # a site is what drew two hundred groups of one box (0038).
    assert rules.resolve(_device("b", "labswitch")) == "unplaced"
    assert rules.resolve(_device("c", "unknown-003")) == "unplaced"
    assert rules.resolve(_device("d", "fr-01-s00-a001")) == "fr-01"


def test_a_configured_pattern_wins_over_the_name() -> None:
    rules = SiteRules(patterns=(SitePattern.of("Lab", "fe-0*"),))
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


def test_a_device_with_no_role_at_all_sits_at_the_bottom_of_its_group() -> None:
    """Something another switch mentioned, that nobody has ever logged in to."""
    devices = {
        "a": _device("a", "gx-11-s72-p1", role=Role.BCB),
        "b": Device(id="b", name="gx-11-s72-p2", status=Status.UNREACHABLE),
    }
    geometry = arrange(devices, place(devices))
    assert geometry.boxes["b"].y > geometry.boxes["a"].y


def test_a_core_we_could_not_read_is_still_drawn_as_a_core() -> None:
    """Position is the topology (0015); the dashed outline is what we could read.

    A dead BCB put in a row of its own lands underneath the access switches
    that hang off it, and takes half of a vIST pair with it.
    """
    devices = {
        "a": _device("a", "gx-11-c01", role=Role.BCB, vist_peer="b"),
        "b": Device(
            id="b", name="gx-11-c02", role=Role.BCB, status=Status.UNREACHABLE, vist_peer="a"
        ),
        "c": _device("c", "gx-11-s01", role=Role.ACCESS),
    }
    geometry = arrange(devices, place(devices))
    assert geometry.boxes["a"].y == geometry.boxes["b"].y
    assert geometry.boxes["c"].y > geometry.boxes["a"].y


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


def test_what_the_address_itself_says_needs_no_table() -> None:
    """The second nibble is a fact about the address, and often the whole answer."""
    multicast = oui.lookup("01:00:5e:00:00:01")
    assert multicast.multicast
    assert "not a device" in multicast.describe()

    local = oui.lookup("02:42:ac:11:00:02")  # a container bridge
    assert local.describe() == "locally administered"
    assert local.known


def test_a_vendor_and_a_locally_administered_bit_are_both_said() -> None:
    origin = oui.Origin(vendor="Extreme Networks", locally_administered=True)
    assert origin.describe() == "Extreme Networks (locally administered)"
    assert oui.Origin(vendor="Extreme Networks").describe() == "Extreme Networks"
    assert not oui.Origin().known


def test_an_ieee_csv_export_is_read_when_one_is_configured(tmp_path: Path) -> None:
    """0014 and the no-outbound rule: a human downloads it, netmapper only reads it."""
    path = tmp_path / "oui.csv"
    path.write_text(
        "Registry,Assignment,Organization Name,Organization Address\n"
        "MA-L,AABBCC,Example Industries,Somewhere\n"
    )
    assert oui.lookup("aa:bb:cc:00:00:01", path).vendor == "Example Industries"


def test_an_ieee_txt_export_is_read_too(tmp_path: Path) -> None:
    path = tmp_path / "oui.txt"
    path.write_text("AA-BB-CD   (hex)\t\tExample Industries GmbH\n\nnot a line\n")
    assert oui.lookup("aa:bb:cd:00:00:01", path).vendor == "Example Industries GmbH"


def test_a_configured_file_that_is_not_there_falls_back_rather_than_failing(
    tmp_path: Path,
) -> None:
    """A plan does not fail over a vendor label, so a missing table is a blank one."""
    missing = tmp_path / "nowhere.csv"
    assert oui.lookup("00:04:96:12:34:56", missing).vendor  # the shipped table still answers
    assert oui.lookup("aa:bb:ce:00:00:01", missing).vendor == ""


def test_a_big_tier_wraps_towards_a_rectangle() -> None:
    """Six to a row is right for a handful of cores and wrong for two hundred
    access switches: that is a column thirty rows deep on a canvas nothing fits
    on (0038).
    """
    assert layout._wrap_at(4) == layout.TIER_WRAP
    assert layout._wrap_at(6) == layout.TIER_WRAP
    wide = layout._wrap_at(200)
    assert wide > layout.TIER_WRAP
    assert wide * wide >= 200  # it is a rectangle, not a column


def test_a_link_ends_at_the_border_of_its_box_not_in_the_middle() -> None:
    """Boxes are painted over the links, so a line drawn centre to centre and
    passing behind three other boxes looks like three lines starting nowhere.
    """
    box = layout.Box(device_id="a", x=0, y=0, width=100, height=50)
    assert layout._edge(box, (50, 25), (500, 25)) == (100, 25)
    assert layout._edge(box, (50, 25), (50, 500)) == (50, 50)


def test_a_bundle_of_eight_still_leaves_every_box_it_names() -> None:
    """An MLT of eight is eight lines, and all sixteen ends land on their box.

    The fan used to slide the whole segment sideways and then ask `_edge` where
    it crossed the border - but `_edge` measures from a box's centre, and an
    offset start is not the centre, so the answer was wrong by the whole
    offset. With 2-member bundles nothing shows. With 8-member MLTs the fan is
    wider than a box is tall, and half of a real plan's line ends floated in
    open space near a device rather than touching it: 3888 of 7834 on a
    490-device estate, up to 50px adrift (0042).

    This is the shape of that estate's worst case - a wide bundle between two
    boxes side by side, where the fan spreads across the short edge.
    """
    devices = {
        "a": Device(id="a", name="a", status=Status.READ),
        "b": Device(id="b", name="b", status=Status.READ),
    }
    bundle = [Link(a="a", b="b", a_port=f"1/{n}", b_port=f"1/{n}", tags=("mlt",)) for n in range(8)]
    placement = site.place(devices, site.SiteRules())
    geometry = layout.arrange(devices, placement)

    placed = layout.link_ends(geometry, bundle)
    assert len(placed) == 8
    for link in bundle:
        for point, device_id in zip(placed[id(link)], (link.a, link.b), strict=True):
            box = geometry.boxes[device_id]
            assert box.x - 0.5 <= point[0] <= box.x + box.width + 0.5, (device_id, point)
            assert box.y - 0.5 <= point[1] <= box.y + box.height + 0.5, (device_id, point)
    # And they are still eight distinct lines, not eight copies of one.
    starts = {placed[id(link)][0] for link in bundle}
    assert len(starts) == 8


@pytest.mark.parametrize(
    ("seconds", "said"),
    [
        (5, "5s"),
        (59, "59s"),
        (60, "1m"),
        (95, "1m 35s"),
        (3600, "1h"),
        (5400, "1h 30m"),
        (86400, "1d"),
        (90000, "1d 1h"),  # 90000 - 86400 is exactly an hour
    ],
)
def test_a_duration_is_said_in_two_units_at_most(seconds: int, said: str) -> None:
    """Largest first, and never more than two: the point is to be read at a
    glance. It covers days because it also says how old a continued plan is,
    and `3652645m` is not an answer to that question (0043).
    """
    assert collect.spoken(seconds) == said


# ------------------------------------------------------- run identity (phase 1)
#
# The two failures these are written against both produce an enormous, plausible
# drift report rather than an error, which is why they went unnoticed until
# something other than a person started making runs.


def _stored(store: RunStore, run_id: str, **run_fields: object) -> Plan:
    """One saved run, with whatever run fields the test is about."""
    plan = _plan(_device("a", "sw-a"))
    plan.run.run_id = run_id
    for key, value in run_fields.items():
        setattr(plan.run, key, value)
    store.save(plan)
    return plan


def test_the_limits_a_run_was_given_are_recorded_on_it(tmp_path: Path) -> None:
    """A limit nobody wrote down is a limit nobody can account for afterwards."""
    options = Options(
        max_hops=1,
        expand_hops=0,
        areas=("0001",),
        dial_rules=DialRules(never=parse_patterns(["fw-*"])),
    )
    bounds = options.bounds

    assert bounds.max_hops == 1
    assert bounds.areas == ("0001",)
    assert bounds.dial_never == ("fw-*",)

    store = RunStore(tmp_path)
    _stored(store, "2026-01-01T00-00-00", bounds=bounds, trigger="scheduled", label="audit")
    back = store.load("2026-01-01T00-00-00").run

    assert back.bounds == bounds
    assert back.trigger == "scheduled"
    assert back.label == "audit"
    # And without rebuilding a megabyte of devices, which is what makes looking
    # past several runs for a baseline affordable.
    assert store.load_info("2026-01-01T00-00-00").bounds == bounds


def test_an_unfinished_run_is_not_a_baseline(tmp_path: Path) -> None:
    """Diffing against a run that stopped reports what it never reached as gone."""
    store = RunStore(tmp_path)
    _stored(store, "2026-01-01T00-00-00")
    _stored(store, "2026-02-01T00-00-00", stopped="the time budget ran out")
    current = _stored(store, "2026-03-01T00-00-00")

    baseline = store.baseline_for(current)

    assert baseline.plan is not None
    assert baseline.plan.run.run_id == "2026-01-01T00-00-00"
    assert baseline.skipped == (
        ("2026-02-01T00-00-00", "it did not finish: the time budget ran out"),
    )


def test_a_run_that_asked_a_different_question_is_not_a_baseline(tmp_path: Path) -> None:
    """The one that will actually happen: a manual look at one switch at 14:00.

    A `--scope seed` run and a nightly sweep are both correct plans. Comparing
    them reports the whole estate vanishing, and then coming back the next night.
    """
    store = RunStore(tmp_path)
    sweep = Options().bounds
    one_switch = Options(max_hops=0, read_fabric=False).bounds

    _stored(store, "2026-01-01T00-00-00", bounds=sweep)
    _stored(store, "2026-01-02T12-00-00", bounds=one_switch, trigger="manual")
    current = _stored(store, "2026-01-03T00-00-00", bounds=sweep, trigger="scheduled")

    baseline = store.baseline_for(current)

    assert baseline.plan is not None
    assert baseline.plan.run.run_id == "2026-01-01T00-00-00"
    assert baseline.skipped == (("2026-01-02T12-00-00", "it was run with different limits"),)


def test_a_run_from_another_seed_is_not_a_baseline(tmp_path: Path) -> None:
    """A plan is a walk out from one switch, so two seeds are two estates (0043)."""
    store = RunStore(tmp_path)
    _stored(store, "2026-01-01T00-00-00", seed="other-switch")
    current = _stored(store, "2026-02-01T00-00-00", seed="s")

    baseline = store.baseline_for(current)

    assert baseline.plan is None
    assert baseline.skipped == (("2026-01-01T00-00-00", "it started from other-switch, not s"),)


def test_a_seed_is_compared_without_caring_about_spacing_or_case(tmp_path: Path) -> None:
    store = RunStore(tmp_path)
    _stored(store, "2026-01-01T00-00-00", seed="SW-A ")
    current = _stored(store, "2026-02-01T00-00-00", seed="sw-a")

    assert store.baseline_for(current).plan is not None


def test_pace_and_workers_do_not_stop_two_runs_being_compared(tmp_path: Path) -> None:
    """They change how long a run takes, not what it is allowed to reach."""
    store = RunStore(tmp_path)
    _stored(store, "2026-01-01T00-00-00", bounds=Options(workers=4, pace=0.0).bounds)
    current = _stored(store, "2026-02-01T00-00-00", bounds=Options(workers=1, pace=2.5).bounds)

    assert store.baseline_for(current).plan is not None


def test_an_old_snapshot_without_bounds_still_loads(tmp_path: Path) -> None:
    """Schema 5 added the bounds; a run written before it is still readable."""
    store = RunStore(tmp_path)
    _stored(store, "2026-01-01T00-00-00")
    path = store.run_dir("2026-01-01T00-00-00") / "run.json"
    raw = json.loads(path.read_text())
    del raw["run"]["bounds"]
    del raw["run"]["trigger"]
    path.write_text(json.dumps(raw))

    run = store.load("2026-01-01T00-00-00").run
    assert run.bounds == Bounds()
    assert run.trigger == "manual"
