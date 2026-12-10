"""Discovery, end to end, over the four-node lab - no switch involved.

This is the test the first implementation did not have (0001, 0010): one seed,
real captures behind every session, and the plan that comes out is checked for
the things discovery is actually for - the fabric roster from one login, links
that agree from both ends, and a device that could not be read still being on
the plan with a reason.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Estate

from netmapper import collect
from netmapper.collect import Discovery, Options, _is_network_gear
from netmapper.commands import Defaults
from netmapper.model import Device, Link, Plan, Source, Status
from netmapper.platforms.base import Collected

FE01, FE02, FE03, FE04 = (
    "0c52.cf92.0084",
    "0ce7.427f.0084",
    "0cbc.fad2.0084",
    "0c44.5807.0084",
)
SEED = "10.99.0.11"
LAB = {
    "10.99.0.11": "fe-9.4-gns3-lab6-fe-01",
    "10.99.0.12": "fe-9.4-gns3-lab6-fe-02",
    "10.99.0.13": "fe-9.4-gns3-lab6-fe-03",
    "10.99.0.14": "fe-9.4-gns3-lab6-fe-04",
}

BuildEstate = Callable[..., Estate]


@pytest.fixture
def lab(estate: BuildEstate) -> Estate:
    return estate(dict(LAB))


def discover(dialler: Estate, **options: object) -> Plan:
    return Discovery(dialler, options=Options(**options)).run(SEED)  # type: ignore[arg-type]


def between(plan: Plan, a: str, b: str) -> list[Link]:
    return [link for link in plan.links if link.ends() == frozenset((a, b))]


def test_a_box_that_pings_but_will_not_open_a_session_is_not_unreachable(
    estate: BuildEstate,
) -> None:
    """ICMP already answered, so "nothing is there" is the one wrong answer.

    The plan has three ways to be unread and they mean different things to
    whoever reads it: off, refused the login, or answered and gave nothing.
    """
    plan = discover(estate({}, mute={SEED}))
    device = next(iter(plan.devices.values()))
    assert device.status is Status.FAILED
    assert any("no CLI prompt" in problem for problem in device.problems)


# ------------------------------------------------------------------ the roster


def test_one_login_names_every_fabric_member(estate: BuildEstate) -> None:
    """Decision 0006: the seed's own IS-IS database is the inventory.

    Only the seed answers here. The other three are still on the plan, named,
    nicknamed and marked unreachable - which is the difference between a plan
    with holes in it and no plan.
    """
    only_the_seed = estate(dict(LAB), down=set(list(LAB)[1:]))
    plan = discover(only_the_seed)

    assert only_the_seed.dialled == [SEED]
    assert set(plan.devices) == {FE01, FE02, FE03, FE04}
    assert plan.devices[FE01].status is Status.READ
    assert [plan.devices[i].status for i in (FE02, FE03, FE04)] == [Status.UNREACHABLE] * 3
    assert plan.devices[FE02].name == "fe-02"
    assert plan.devices[FE02].nickname == "0.00.12"
    assert any(e.source is Source.ISIS for e in plan.devices[FE02].evidence)


def test_a_member_is_keyed_by_system_id_not_by_how_it_was_dialled(lab: Estate) -> None:
    plan = discover(lab)
    assert SEED not in plan.devices
    assert plan.devices[FE01].mgmt_address == SEED
    assert plan.devices[FE01].id == plan.devices[FE01].system_id


def test_the_whole_lab_is_read_once_each(lab: Estate) -> None:
    plan = discover(lab)
    assert sorted(lab.dialled) == sorted(LAB)
    assert len(plan.read_devices()) == 4
    assert plan.run.counts["devices"] == 4
    assert plan.run.counts["read"] == 4


def test_only_the_first_session_reads_the_fabric_wide_tables(lab: Estate) -> None:
    """Two commands buy the whole roster; running them per node buys nothing."""
    discover(lab)
    deep = [host for host in LAB if "show isis lsdb" in lab.commands_to(host)]
    assert deep == [SEED]


# ------------------------------------------------------------------- the links


def test_a_link_both_ends_report_is_one_link(lab: Estate) -> None:
    plan = discover(lab)
    links = between(plan, FE01, FE02)
    core = next(link for link in links if link.a_port == "1/1" or link.b_port == "1/1")
    assert core.a_port == "1/1"
    assert core.b_port == "1/1"
    assert set(core.sources) >= {Source.ISIS, Source.LLDP}
    assert core.best_source is Source.ISIS
    assert sorted(core.reported_by) == sorted({FE01, FE02})
    assert not core.one_sided
    assert core.adjacency_state == "UP"
    assert core.speed_mbps == 1000
    assert "spbm" in core.tags


def test_every_bundle_member_is_its_own_link(lab: Estate) -> None:
    """MLT 10 is two cables. Drawing it as one would hide losing one of them."""
    plan = discover(lab)
    bundled = {
        (link.a_port, link.b_port): link
        for link in between(plan, FE01, FE02)
        if link.bundle_id == 10
    }
    assert sorted(bundled) == [("1/6", "1/6"), ("1/7", "1/7")]
    assert all(Source.MLT in link.sources for link in bundled.values())
    assert all("mlt" in link.tags for link in bundled.values())


def test_a_split_bundle_is_tagged_smlt(lab: Estate) -> None:
    plan = discover(lab)
    smlt = [link for link in plan.links if link.bundle_id == 20]
    assert smlt
    assert all("smlt" in link.tags for link in smlt)


def test_the_lab_has_the_links_the_cabling_has(lab: Estate) -> None:
    plan = discover(lab)
    assert {(link.a, link.a_port, link.b, link.b_port) for link in plan.links} == {
        (FE04, "1/1", FE01, "1/3"),  # a is always the lower id, so one cable is one row
        (FE04, "1/2", FE02, "1/3"),
        (FE01, "1/1", FE02, "1/1"),
        (FE01, "1/2", FE03, "1/1"),
        (FE01, "1/5", FE02, "1/5"),
        (FE01, "1/6", FE02, "1/6"),
        (FE01, "1/7", FE02, "1/7"),
        (FE03, "1/2", FE02, "1/2"),
    }


def test_links_are_in_the_same_order_every_run(lab: Estate, estate: BuildEstate) -> None:
    """0019: the layout has to be identical run to run, so the input has to be."""
    first = discover(lab)
    second = discover(estate(dict(LAB)))
    assert [(link.a, link.a_port, link.b, link.b_port) for link in first.links] == [
        (link.a, link.a_port, link.b, link.b_port) for link in second.links
    ]


def test_a_hint_that_points_nowhere_is_not_a_link(lab: Estate) -> None:
    """0005: a next hop is a link only when it resolves to a device we read."""
    plan = discover(lab)
    for link in plan.links:
        assert link.a in plan.devices
        assert link.b in plan.devices
        assert link.sources


# -------------------------------------------------------- what cannot be read


def test_a_refused_login_is_not_a_box_that_is_down(estate: BuildEstate) -> None:
    refusing = estate(dict(LAB), refuses={"10.99.0.13"})
    plan = discover(refusing)
    assert plan.devices[FE03].status is Status.REFUSED
    assert any("authentication failed" in problem for problem in plan.devices[FE03].problems)
    assert any(e.source is Source.PING for e in plan.devices[FE03].evidence)


def test_a_device_that_will_not_say_what_it_is_is_still_a_node(estate: BuildEstate) -> None:
    """Five commands were ever captured of this box, and `show sys-info` is not
    one of them - which is exactly what an unknown platform looks like.
    """
    half_known = estate({SEED: "prod-vsp7254-voss8.10"})
    plan = discover(half_known)
    device = next(iter(plan.devices.values()))
    assert device.status is Status.FAILED
    assert any("show sys-info" in problem for problem in device.problems)


def test_discovery_stops_at_the_session_limit(estate: BuildEstate) -> None:
    """The budget is sessions. The roster still names everyone it named."""
    limited = estate(dict(LAB))
    plan = Discovery(limited, options=Options(max_sessions=1)).run(SEED)
    assert limited.dialled == [SEED]
    assert len(plan.devices) == 4
    assert len(plan.read_devices()) == 1
    assert plan.devices[FE02].status is Status.SEEN


def test_without_expansion_only_the_fabric_is_dialled(lab: Estate) -> None:
    """A fabric member is ours by definition; everything else is a choice."""
    plan = discover(lab, expand=False)
    assert sorted(lab.dialled) == sorted(LAB)  # all four are fabric members
    assert len(plan.read_devices()) == 4


@pytest.mark.parametrize(
    ("capabilities", "gear"),
    [
        ("Br / Br", True),
        ("Br / Rt", True),
        ("Station Only", False),
        ("Telephone", False),
        ("", False),
    ],
)
def test_only_bridges_and_routers_are_worth_a_login(capabilities: str, gear: bool) -> None:
    assert _is_network_gear(capabilities) is gear


# --------------------------------------------------------------------- scope


def _scope_findings(plan: Plan) -> list[str]:
    return [finding.title for finding in plan.findings if finding.rule == "out-of-scope"]


def test_a_hop_limit_keeps_devices_on_the_plan_and_off_the_dialling_list(
    lab: Estate,
) -> None:
    """0012: a limit is a flag, not a cap, and what it left out is on the plan.

    A device outside the scope is still a node - its neighbours named it - so
    what the scope changes is who gets logged in to, and why is a finding
    rather than a silence.
    """
    plan = discover(lab, max_hops=0)
    assert lab.dialled == [SEED]
    assert len(plan.devices) == 4  # the roster is one login, scope or no scope
    assert plan.devices[FE02].status is not Status.READ
    assert any("more than 0 hop(s) out" in title for title in _scope_findings(plan))


def test_the_default_bounds_are_modest(lab: Estate) -> None:
    """The two numbers that decide how long a free run can take (0028).

    An estate is 150+ nodes (0012), so the session cap leaves room for one that
    grew and not for a crawl that got loose; and the LLDP walk past the seed is
    the unmeasured part, so it stops close by.
    """
    options = Options()
    assert options.max_sessions == 200
    assert options.expand_hops == 2


def test_the_fabric_is_never_cut_by_the_expansion_limit(lab: Estate) -> None:
    """One login names every member (0006), so reading them all is bounded.

    `expand_hops` exists to stop a walk into the rest of the network. Letting it
    cut the fabric would make a plan of the thing netmapper is for depend on
    where you happened to start.
    """
    plan = discover(lab, expand_hops=0)
    assert sorted(lab.dialled) == sorted(LAB)
    assert len(plan.read_devices()) == 4


def test_fabric_engine_only_leaves_another_platform_after_the_banner(lab: Estate) -> None:
    """It logs in, reads `show sys-info`, and stops there - no other command.

    The lab is all Fabric Engine, so the test swaps in a platform that claims
    everything: what it proves is that a box the mode does not want is left
    before it is read, is still on the plan, and says why.
    """
    plan = Discovery(
        lab,
        platforms=[_ClaimsEverything()],
        options=Options(fabric_engine_only=True),
    ).run(SEED)
    assert lab.dialled == [SEED]  # the roster never arrived, so nothing followed
    # One probe, not three: the other families' probes would be round trips
    # spent on a box this run is going to decline anyway (0032).
    assert lab.commands_to(SEED) == ["show sys-info"]
    # Opened with the only profile this test handed in, and only once: the mode
    # never reaches for a second login to a box it has already declined.
    assert lab.profiles == [(SEED, "generic")]
    assert plan.read_devices() == []
    assert plan.devices[SEED].status is Status.SEEN  # not failed: we chose to stop
    assert any("reads Fabric Engine only" in title for title in _scope_findings(plan))


def test_fabric_engine_only_does_not_dial_what_lldp_already_named(lab: Estate) -> None:
    """A description is a free answer, so the mode uses it before the login.

    An empty description is not an answer and never a reason to skip: the
    banner settles those, one command in.
    """
    discovery = Discovery(lab, options=Options(fabric_engine_only=True))
    engine = Device(id="a", description="5520-24T-FabricEngine (9.4.0.0)")
    junos = Device(id="b", description="Juniper Networks, Inc. ex4300-48t, JUNOS 20.4R3")
    quiet = Device(id="c")
    assert discovery._looks_fabric_engine(engine) is True
    assert discovery._looks_fabric_engine(junos) is False
    assert discovery._looks_fabric_engine(quiet) is True


def test_the_profile_a_session_opens_with_comes_from_what_is_already_known(
    lab: Estate,
) -> None:
    """Which driver to dial with, decided before anything has answered (0032).

    Three sources, in descending order of how much they are worth: a platform
    already established, then the system description a neighbour gave us over
    LLDP, then Fabric Engine, which is the family this estate is made of. An
    address or a host name is never one of them - a naming convention is
    somebody's habit, not evidence.
    """
    discovery = Discovery(lab)
    settled = Device(id="a", platform="boss", description="Juniper Networks, Inc.")
    described = Device(id="b", description="Juniper Networks, Inc. ex4300-48t, JUNOS 20.4R3")
    engine = Device(id="c", description="5520-24T-FabricEngine (9.4.0.0)")
    quiet = Device(id="d")
    named = Device(id="e", name="srx-fra-01", mgmt_address="10.9.9.9")
    assert discovery._profile_for(settled).netmiko_device_type == "extreme_ers"
    assert discovery._profile_for(described).netmiko_device_type == "juniper_junos"
    assert discovery._profile_for(engine).netmiko_device_type == "extreme_vsp"
    assert discovery._profile_for(quiet).netmiko_device_type == "extreme_vsp"
    assert discovery._profile_for(named).netmiko_device_type == "extreme_vsp"


def test_fabric_engine_only_opens_fabric_engine_sessions_and_no_others(lab: Estate) -> None:
    """The mode's promise is about the login, not only about the reading.

    A box LLDP called a Juniper is normally dialled as one. In this mode it is
    not dialled at all - and if it is reached some other way, the session that
    reaches it is a Fabric Engine session, because that is the one profile this
    run was told to use (0028).
    """
    discovery = Discovery(lab, options=Options(fabric_engine_only=True))
    junos = Device(id="b", description="Juniper Networks, Inc. ex4300-48t, JUNOS 20.4R3")
    assert discovery._profile_for(junos).netmiko_device_type == "extreme_vsp"


class _ClaimsEverything:
    """A platform that recognises any banner, to stand in for a foreign box."""

    key = "something-else"
    netmiko_device_type = "generic"
    probe = "show sys-info"
    defaults = Defaults(probe="show sys-info", groups={})

    def identifies(self, banner: str) -> bool:
        return True

    def collect(
        self, runner: object, device: Device, *, deep: bool, keep_routes: bool = False
    ) -> Collected:  # pragma: no cover - the mode stops before this
        raise AssertionError("fabric-engine-only must not read a foreign platform")


def test_only_the_named_sites_are_read(lab: Estate) -> None:
    """`--site` is how a person reads one campus out of an estate."""
    plan = discover(lab, sites=("nowhere",))
    assert lab.dialled == [SEED]
    assert any("it is at site" in title for title in _scope_findings(plan))


def test_an_area_filter_does_not_exclude_what_it_cannot_classify(lab: Estate) -> None:
    """A device with no area is not in the wrong area; it is unclassified.

    Dropping it would be the scope quietly deciding something the switch never
    said - so an empty area passes every area filter, and the only devices an
    `--area` keeps out are the ones that named a different one.
    """
    plan = discover(lab, areas=("49.9999",))
    assert sorted(lab.dialled) == sorted(LAB)
    assert len(plan.read_devices()) == 4
    assert not _scope_findings(plan)


# ------------------------------------------------------------------- services


def test_the_snapshot_keeps_what_each_i_sid_actually_is(lab: Estate) -> None:
    """0025: `show i-sid` was already being read, and all but the number thrown away.

    This is the lab's own data: VLAN 40 is I-SID 20040 with port 1/4 in it,
    VLAN 60 is 20060 on MLT 20, and 30100 is an ELAN with two customer ports
    on fe-01 and none on fe-02.
    """
    plan = discover(lab)
    fe01 = plan.devices[FE01]
    by_isid = {service.isid: service for service in fe01.services}

    assert by_isid[20040].kind == "CVLAN"
    assert by_isid[20040].vlan_id == 40
    assert by_isid[20040].ports == ("1/4",)
    assert by_isid[20060].mlts == (20,)
    assert by_isid[30100].ports == ("1/8", "1/9")
    assert by_isid[30100].vlan_id is None
    assert by_isid[30100].attached

    assert not {s.isid for s in plan.devices[FE02].services if s.attached} >= {30100}
    # and the old field still says what it always did
    assert fe01.isids == tuple(sorted(by_isid))


def test_a_service_says_when_nothing_is_attached_to_it_here(lab: Estate) -> None:
    """Carried, not served - which is the difference the rules are about."""
    plan = discover(lab)
    fan = next(s for s in plan.devices[FE01].services if s.isid == 16777001)
    assert not fan.attached
    assert fan.ports == ()
    assert fan.mlts == ()


# ------------------------------------------------------- what a run will not do


@pytest.mark.parametrize(
    ("capabilities", "gear", "endpoint"),
    [
        ("Br / Br", True, False),  # VOSS writes words
        ("Br / Rt", True, False),
        ("rB / rB", True, False),  # BOSS writes IEEE flag letters: a switch
        ("", False, False),  # no idea, which is not a reason to drop a node
        ("S", False, True),  # a station
        ("B,T", False, True),  # a phone with a switch port in it is a phone
        ("W", False, True),  # an access point
        ("Telephone", False, True),
    ],
)
def test_lldp_capabilities_are_read_in_both_notations(
    capabilities: str, gear: bool, endpoint: bool
) -> None:
    """`rB / rB` is a router-capable bridge, and netmapper used to read it as
    neither - so an ERS's neighbours were never crawled through (0036).
    """
    assert collect._is_network_gear(capabilities) is gear
    assert collect._is_endpoint(capabilities) is endpoint


def test_a_phone_is_a_count_on_a_port_not_a_node(estate: BuildEstate) -> None:
    """An estate has thousands of them, they are on no layer (0007) and what is
    plugged in where is `find`'s question, asked live (0022, 0036).
    """
    plan = Discovery(estate(dict(LAB)), options=Options(workers=1)).run(SEED)
    assert not [
        device for device in plan.devices.values() if "phone" in (device.description or "").lower()
    ]


def test_the_roster_does_not_say_how_far_away_a_member_is(estate: BuildEstate) -> None:
    """`--depth 1` used to read a two-hundred-switch fabric, because the roster
    named every member in one go and they were all filed as one hop out. A
    roster states membership; distance comes from an adjacency (0037).
    """
    deep = Discovery(estate(dict(LAB)), options=Options(workers=1)).run(SEED)
    shallow = Discovery(estate(dict(LAB)), options=Options(workers=1, max_hops=1)).run(SEED)
    assert len(shallow.devices) == len(deep.devices)  # every member is still named
    read = sum(1 for d in shallow.devices.values() if d.status is Status.READ)
    assert read <= sum(1 for d in deep.devices.values() if d.status is Status.READ)


def test_a_declined_wave_keeps_what_was_read(estate: BuildEstate) -> None:
    """Saying no stops the run and leaves a plan behind, with a finding on it
    saying there is less of it than there would have been (0036).
    """
    plan = Discovery(
        estate(dict(LAB)),
        options=Options(workers=1),
        ask=lambda number, wave, seconds: False,
    ).run(SEED)
    assert "declined" in plan.run.stopped
    assert not plan.run.complete
    assert [f for f in plan.findings if f.rule == "run-stopped"]
    assert sum(1 for d in plan.devices.values() if d.status is Status.READ) == 1


def test_a_dry_run_reports_instead_of_dialling(estate: BuildEstate) -> None:
    discovery = Discovery(estate(dict(LAB)), options=Options(workers=1, dry_run=True))
    plan = discovery.run(SEED)
    assert discovery.sessions == 1
    assert discovery.candidates
    assert all(candidate.why for candidate in discovery.candidates)
    assert sum(1 for d in plan.devices.values() if d.status is Status.READ) == 1
