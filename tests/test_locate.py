"""`netmapper find`, walking the lab's fabric the way the FDB says to (0008).

The lab's VLAN 4000 has fe-02's own interface MAC learned on fe-01 with
`TUNNEL fe-02` against it, which is the whole mechanism in one row: the first
switch asked does not have the device, it has a pointer to the switch that does.
"""

from __future__ import annotations

import socket
from collections.abc import Callable

import pytest
from conftest import Estate

from netmapper.collect import Discovery
from netmapper.locate import Answer, Locator
from netmapper.model import Device, Plan, RunInfo, Status
from netmapper.platforms.base import Runner

LAB = {
    "10.99.0.11": "fe-9.4-gns3-lab6-fe-01",
    "10.99.0.12": "fe-9.4-gns3-lab6-fe-02",
    "10.99.0.13": "fe-9.4-gns3-lab6-fe-03",
    "10.99.0.14": "fe-9.4-gns3-lab6-fe-04",
}
FE02_INTERFACE_MAC = "0c:e7:42:7f:01:01"
FE02_INTERFACE_IP = "192.168.255.2"

BuildEstate = Callable[..., Estate]


@pytest.fixture
def lab(estate: BuildEstate) -> Estate:
    return estate(dict(LAB))


@pytest.fixture
def plan(lab: Estate) -> Plan:
    discovered = Discovery(lab).run("10.99.0.11")
    lab.sessions.clear()  # the find's own sessions, from here on
    return discovered


def test_a_mac_is_followed_through_the_fabric(plan: Plan, lab: Estate) -> None:
    answer = Locator(plan=plan, dialler=lab).find(FE02_INTERFACE_MAC)
    assert answer.mac == FE02_INTERFACE_MAC
    assert answer.asked == ["fe-01", "fe-02"]  # the tunnel said where to go
    assert answer.found
    best = answer.best
    assert best is not None
    assert best.device_label == "fe-02"
    assert best.learned_locally
    assert best.hops == ("fe-01", "fe-02")
    assert any("behind fe-02" in note for note in answer.notes)


def test_an_address_becomes_a_mac_in_arp_first(plan: Plan, lab: Estate) -> None:
    answer = Locator(plan=plan, dialler=lab).find(FE02_INTERFACE_IP)
    assert answer.mac == FE02_INTERFACE_MAC
    assert any("is 0c:e7:42:7f:01:01" in note for note in answer.notes)
    assert answer.found


def test_a_find_is_two_or_three_sessions_not_a_sweep(plan: Plan, lab: Estate) -> None:
    Locator(plan=plan, dialler=lab).find(FE02_INTERFACE_MAC)
    assert len(lab.dialled) <= 3


def test_a_mac_nobody_has_seen_says_where_it_looked(plan: Plan, lab: Estate) -> None:
    answer = Locator(plan=plan, dialler=lab).find("00:11:22:33:44:55")
    assert not answer.found
    assert sorted(answer.asked) == ["fe-01", "fe-02", "fe-03", "fe-04"]
    assert all("is in neither FDB" in note for note in answer.notes if "FDB" in note)


def test_a_session_budget_stops_a_find(plan: Plan, lab: Estate) -> None:
    answer = Locator(plan=plan, dialler=lab, max_sessions=2).find("00:11:22:33:44:55")
    assert len(answer.asked) == 2
    assert any("stopped after 2 sessions" in note for note in answer.notes)


def test_a_reference_that_is_neither_is_refused(plan: Plan, lab: Estate) -> None:
    answer = Locator(plan=plan, dialler=lab, resolve_names=False).find("not-a-thing")
    assert not answer.found
    assert not lab.dialled
    assert "--no-dns means it stays one" in answer.notes[0]
    assert "is not a MAC or an address" in answer.notes[1]


def test_a_host_name_is_resolved_through_dns_and_the_answer_says_so(
    plan: Plan, lab: Estate, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What people actually have is a name: a ticket says "pc-4711 cannot print".

    The resolver is the system's, which is the same one that turns a switch
    name into a session - netmapper itself asks nothing of the network beyond
    the devices (0029). Stubbed here, because a test must not depend on the
    DNS of whoever is running it.
    """
    monkeypatch.setattr(
        socket, "getaddrinfo", lambda *args, **kwargs: [(2, 1, 6, "", ("10.99.0.77", 0))]
    )
    answer = Locator(plan=plan, dialler=lab).find("pc-4711.corp.example")
    assert answer.ip_address == "10.99.0.77"
    assert any("resolved to 10.99.0.77 (DNS)" in note for note in answer.notes)
    assert lab.dialled  # it went on to ask the switches about that address


def test_a_name_dns_does_not_know_says_that_plainly(
    plan: Plan, lab: Estate, monkeypatch: pytest.MonkeyPatch
) -> None:
    def refuse(*args: object, **kwargs: object) -> list[object]:
        raise OSError("Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    answer = Locator(plan=plan, dialler=lab).find("pc-4711.corp.example")
    assert not answer.found
    assert not lab.dialled
    assert "DNS has no IPv4 address for pc-4711.corp.example" in answer.notes[0]


def test_the_device_to_start_from_can_be_named(plan: Plan, lab: Estate) -> None:
    answer = Locator(plan=plan, dialler=lab).find("00:11:22:33:44:55", start="fe-03")
    assert answer.asked[0] == "fe-03"


def test_find_does_not_write_to_the_plan(plan: Plan, lab: Estate) -> None:
    """A stored run is evidence of when it was made; find must not edit it."""
    before = {device.id: list(device.problems) for device in plan.devices.values()}
    Locator(plan=plan, dialler=lab).find(FE02_INTERFACE_MAC)
    assert {device.id: device.problems for device in plan.devices.values()} == before


# ------------------------------------------------------- the L2 VSN (I-SID) FDB


ISID_CAPTURE = "doc-derived-9.x"
LOCAL_MAC = "00:50:79:66:68:01"  # learned on Port-1/2, I-SID 30100
REMOTE_MAC = "00:50:79:66:68:02"  # NON-LOCAL, dest-sysname node-b


def _two_node_fabric() -> Plan:
    """Two BEBs in one I-SID. Only node-a has a capture behind it."""
    node_a = Device(
        id="0000.0000.0001",
        name="node-a",
        mgmt_address="10.1.1.1",
        status=Status.READ,
        isids=(30100, 30200),
    )
    node_b = Device(
        id="0000.0000.0002",
        name="node-b",
        mgmt_address="10.1.1.2",
        status=Status.READ,
    )
    return Plan(
        run=RunInfo(run_id="2026-01-01T00-00-00", started="", seed="10.1.1.1"),
        devices={node_a.id: node_a, node_b.id: node_b},
    )


def test_a_mac_in_an_isid_is_found_on_the_port_it_is_on(estate: BuildEstate) -> None:
    """The L2 VSN table, which is where a fabric keeps the MACs the VLAN table does not."""
    dialler = estate({"10.1.1.1": ISID_CAPTURE})
    answer = Locator(plan=_two_node_fabric(), dialler=dialler).find(LOCAL_MAC)
    assert answer.found
    best = answer.best
    assert best is not None
    assert best.device_label == "node-a"
    assert best.port == "1/2"
    assert best.isid == 30100
    assert any("I-SID 30100" in note for note in answer.notes)


def test_an_isid_entry_that_points_elsewhere_names_the_node_it_points_at(
    estate: BuildEstate,
) -> None:
    """NON-LOCAL with a dest-sysname is the fabric saying "not me, him" (0008)."""
    dialler = estate({"10.1.1.1": ISID_CAPTURE})
    answer = Locator(plan=_two_node_fabric(), dialler=dialler).find(REMOTE_MAC)
    assert answer.asked[0] == "node-a"
    assert any("behind node-b" in note for note in answer.notes)
    sighting = answer.sightings[0]
    assert sighting.via_tunnel == "node-b"
    assert not sighting.learned_locally


def test_find_says_so_instead_of_sending_voss_commands_elsewhere() -> None:
    """The fabric will point a find at a BOSS or a Junos box, and
    `show i-sid mac-address-entry` is not a thing on either. One sentence on
    the answer beats three failed commands and a session (0038).
    """
    empty = Plan(run=RunInfo(run_id="r", started="", seed=""), devices={}, links=[])
    locator = Locator(plan=empty, dialler=_NeverDials())
    hit = locator._ask(Device(id="j1", name="rtr-01", platform="junos"), Answer(reference="x"))
    assert "find only knows how to ask Fabric Engine" in hit.note


class _NeverDials:
    """A dialler that fails the test if anything tries to open a session."""

    def open(self, host: str, *, device_type: str = "") -> Runner:  # pragma: no cover
        raise AssertionError(f"find must not open a session to {host}")

    def reachable(self, host: str) -> bool:  # pragma: no cover - not reached
        return True
