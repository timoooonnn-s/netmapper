"""The Fabric Engine platform, against real captures of a four-node lab.

`fe-9.4-gns3-lab6-*` is the richest real capture set there is: four nodes with
IS-IS adjacencies between them, an LACP MLT, an SMLT, I-SIDs with port and MLT
bindings and a VRF - so the mapping onto devices, claims and fabric members is
checked against output a switch actually printed (decision 0010).

`prod-vsp7254-voss8.10` is the other case worth a test: a real box of which only
five commands were ever captured. A platform that cannot read a device it only
half knows is a platform that produces no plan on the day it matters (0005).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Replay

from netmapper.model import Device, Role, Source, Status
from netmapper.platforms.fabric_engine import PLATFORM, port_key

LAB = "fe-9.4-gns3-lab6-fe-01"
PARTIAL = "prod-vsp7254-voss8.10"

OpenCapture = Callable[[str], Replay]


@pytest.fixture
def lab(replay: OpenCapture) -> Replay:
    return replay(LAB)


def read(runner: Replay, *, deep: bool = False, device_id: str = "seed") -> Device:
    device = Device(id=device_id)
    return PLATFORM.collect(runner, device, deep=deep).device


# ------------------------------------------------------------------- recognition


@pytest.mark.parametrize(
    "banner",
    [
        "SysDescr     : 5520-24T-FabricEngine (9.4.0.0)",
        "Chassis            : VSP-7254XSQ",
        "VOSS 8.10.9.0",
    ],
)
def test_identifies_this_estate(banner: str) -> None:
    assert PLATFORM.identifies(banner)


def test_does_not_identify_another_vendor() -> None:
    assert not PLATFORM.identifies("Junos: 21.4R3-S4.9")


# ---------------------------------------------------------------------- identity


def test_identity_comes_from_sys_info_and_isis(lab: Replay) -> None:
    device = read(lab)
    assert device.name == "fe-01"
    assert device.model == "5520-24T-FabricEngine"
    assert device.release == "9.4.0.0"
    assert device.serial == "SIMCF92-0000"
    assert device.base_mac == "0c:52:cf:92:00:00"
    assert device.system_id == "0c52.cf92.0084"
    assert device.nickname == "0.00.11"
    assert device.platform == "fabric_engine"
    assert device.vendor == "Extreme Networks"
    assert device.status is Status.READ
    assert device.in_fabric


def test_home_is_not_an_area_name(lab: Replay) -> None:
    """Every node calls its own area HOME, so grouping by it says nothing."""
    assert read(lab).area == ""


def test_addresses_include_the_clip_and_every_ip_interface(lab: Replay) -> None:
    device = read(lab)
    assert device.mgmt_address == "10.255.0.1"  # the IS-IS ip source-address, a CLIP
    assert device.other_addresses == ("192.168.255.1",)  # the fabric's VLAN interface
    assert device.mgmt_address not in device.other_addresses


def test_the_address_we_dialled_stays_the_management_address(lab: Replay) -> None:
    """collect dials the out-of-band address, which no `show ip interface` of the
    GRT prints. The platform never overwrites it; the CLIP joins the others.
    """
    device = Device(id="seed", mgmt_address="10.99.0.11")
    PLATFORM.collect(lab, device, deep=False)
    assert device.mgmt_address == "10.99.0.11"
    assert "10.255.0.1" in device.other_addresses


def test_a_beb_has_customers_on_it(lab: Replay) -> None:
    device = read(lab)
    assert device.role is Role.BEB
    assert 20040 in device.isids
    assert 30100 in device.isids


# ------------------------------------------------------------------------- ports


def test_ports_carry_speed_media_and_bundle(lab: Replay) -> None:
    device = read(lab)
    port = device.port("1/6")
    assert port is not None
    assert port.speed_mbps == 1000
    assert port.media == "1000BaseTX"
    assert port.oper_up is True
    assert port.admin_up is True
    assert port.mlt_id == 10


def test_ports_are_in_switch_order_not_alphabetical(lab: Replay) -> None:
    names = [port.name for port in read(lab).ports]
    assert names[:3] == ["1/1", "1/2", "1/3"]
    assert names.index("1/2") < names.index("1/10")


def test_port_key_sorts_numerically() -> None:
    assert sorted(["1/10", "1/2", "2/1"], key=port_key) == ["1/2", "1/10", "2/1"]


def test_bundles_know_which_one_is_split(lab: Replay) -> None:
    bundles = {bundle.mlt_id: bundle for bundle in read(lab).bundles}
    assert bundles[10].name == "lacp-to-peer"
    assert bundles[10].members == ("1/6", "1/7")
    assert bundles[10].smlt is False
    assert bundles[10].lacp_up is True
    assert bundles[20].smlt is True


# ----------------------------------------------------------------------- routing


def test_the_grt_is_summarised_without_its_routes(lab: Replay) -> None:
    vrfs = {vrf.name: vrf for vrf in read(lab).vrfs}
    assert "MgmtRouter" not in vrfs  # the out-of-band port is not topology
    grt = vrfs["GlobalRouter"]
    assert grt.prefix_count > 0
    assert all(hop for hop in grt.next_hops)


def test_each_vrf_costs_exactly_one_more_command(replay: OpenCapture) -> None:
    runner = replay("fe-9.4-gns3-lab6-fe-03")
    device = read(runner)
    assert "show ip route vrf blue" in runner.commands
    assert [command for command in runner.commands if command.startswith("show ip route")] == [
        "show ip route",
        "show ip route vrf blue",
    ]
    assert "blue" in {vrf.name for vrf in device.vrfs}


# ------------------------------------------------------------------------ claims


def test_isis_adjacencies_name_the_far_end_by_system_id(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    isis = [claim for claim in collected.claims if claim.source is Source.ISIS]
    assert [(claim.local_port, claim.remote_system_id, claim.remote_name) for claim in isis] == [
        ("1/1", "0ce7.427f.0084", "fe-02"),
        ("1/2", "0cbc.fad2.0084", "fe-03"),
        ("1/3", "0c44.5807.0084", "fe-04"),
    ]
    assert all(claim.adjacency_state == "UP" for claim in isis)
    assert all("spbm" in claim.tags for claim in isis)
    assert all(claim.speed_mbps == 1000 for claim in isis)


def test_lldp_names_the_far_end_by_mac_and_host_name(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    on_1_1 = next(
        claim
        for claim in collected.claims
        if claim.source is Source.LLDP and claim.local_port == "1/1"
    )
    assert on_1_1.remote_name == "fe-02"
    assert on_1_1.remote_mac == "0c:e7:42:7f:00:00"  # the base MAC, not the system id
    assert on_1_1.remote_port == "1/1"
    assert on_1_1.remote_address == "10.99.0.12"


def test_an_lacp_bundle_claims_its_partner_on_every_member(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    mlt = [claim for claim in collected.claims if claim.source is Source.MLT]
    assert {(claim.local_port, claim.bundle_id) for claim in mlt} == {
        ("1/6", 10),
        ("1/7", 10),
        ("1/5", 20),
    }
    assert all(claim.remote_mac == "0c:e7:42:7f:00:00" for claim in mlt)
    assert {claim.tags for claim in mlt if claim.bundle_id == 20} == {("mlt", "smlt")}


def test_route_next_hops_are_hints_deduplicated(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    routes = [claim for claim in collected.claims if claim.source is Source.ROUTE]
    keys = [(claim.local_port, claim.remote_address) for claim in routes]
    assert len(keys) == len(set(keys))
    assert all(claim.remote_address not in collected.device.addresses for claim in routes)


def test_a_lab_without_a_vist_claims_no_pairing(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    assert not [claim for claim in collected.claims if claim.source is Source.VIST]


def test_a_vist_is_claimed_by_its_peer_address(replay: OpenCapture) -> None:
    collected = PLATFORM.collect(replay(PARTIAL), Device(id="seed"), deep=False)
    vist = [claim for claim in collected.claims if claim.source is Source.VIST]
    assert [(claim.remote_address, claim.tags) for claim in vist] == [("10.41.8.10", ("vist",))]


def test_every_claim_identifies_something(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    assert collected.claims
    assert all(claim.identifies_anything() for claim in collected.claims)


# ----------------------------------------------------------- the whole fabric


def test_one_deep_session_names_every_fabric_member(lab: Replay) -> None:
    """Decision 0006: one login, and the fabric's own database names them all."""
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=True)
    assert [
        (member.system_id, member.host_name, member.nickname) for member in collected.fabric_members
    ] == [
        ("0c44.5807.0084", "fe-04", "0.00.14"),
        ("0c52.cf92.0084", "fe-01", "0.00.11"),
        ("0cbc.fad2.0084", "fe-03", "0.00.13"),
        ("0ce7.427f.0084", "fe-02", "0.00.12"),
    ]
    assert all(member.area == "" for member in collected.fabric_members)


def test_a_shallow_session_reads_no_fabric_wide_table(lab: Replay) -> None:
    collected = PLATFORM.collect(lab, Device(id="seed"), deep=False)
    assert collected.fabric_members == []
    assert "show isis lsdb" not in lab.commands
    assert "show isis spbm nick-name" not in lab.commands


# ------------------------------------------------------------- read-only, always


def test_every_command_is_a_show_command(lab: Replay) -> None:
    PLATFORM.collect(lab, Device(id="seed"), deep=True)
    assert lab.commands
    assert all(command.startswith("show ") for command in lab.commands)


# --------------------------------------------------------- a half-known device


def test_a_device_that_answers_five_commands_is_still_read(replay: OpenCapture) -> None:
    runner = replay(PARTIAL)
    device = read(runner, device_id="10.41.8.9")
    assert device.status is Status.READ
    assert device.ports  # what it did answer is on the plan
    assert device.bundles
    assert device.role is Role.ACCESS  # no IS-IS captured, so nothing says otherwise
    assert any("show sys-info" in problem for problem in device.problems)
    assert any("show isis" in problem for problem in device.problems)


def test_an_empty_table_is_an_answer_not_a_problem(replay: OpenCapture) -> None:
    """`fe-9.4-gns3-sw1` has no MLT and no vIST, on purpose."""
    runner = replay("fe-9.4-gns3-sw1")
    device = read(runner)
    assert device.bundles == []
    assert not [problem for problem in device.problems if "show mlt" in problem]
    assert not [problem for problem in device.problems if "virtual-ist" in problem]
