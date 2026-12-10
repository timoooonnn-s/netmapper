"""`--anonymize`: a plan that can be mailed on (0019).

The test that carries the weight is the sweep: anonymise the real lab plan,
serialise it, and look for every value that was replaced. A survivor is a leak.
The rest check that what is left is still a readable network - same subnets, same
vendors, same topology, consistent names.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Estate

from netmapper.anonymize import Vault, anonymize, leaks
from netmapper.collect import Discovery
from netmapper.model import (
    Device,
    Evidence,
    Link,
    Plan,
    Port,
    Route,
    RunInfo,
    Source,
    Status,
    Vrf,
)
from netmapper.rules import annotate
from netmapper.scope import Options

BuildEstate = Callable[..., Estate]
LAB = {f"10.99.0.1{n}": f"fe-9.4-gns3-lab6-fe-0{n}" for n in (1, 2, 3, 4)}
KEY = b"a fixed key, so the test is deterministic"


@pytest.fixture
def lab_plan(estate: BuildEstate) -> Plan:
    plan = annotate(Discovery(estate(dict(LAB))).run("10.99.0.11"))
    plan.run.ran_as = "tbauer"
    plan.run.host = "jump-01.corp.example"
    return plan


def test_nothing_that_was_replaced_survives(lab_plan: Plan) -> None:
    anonymous, vault = anonymize(lab_plan, Vault(key=KEY))
    assert leaks(anonymous, vault) == []


def test_nothing_survives_a_verbose_plan_either(estate: BuildEstate) -> None:
    """The real lab, with every prefix kept (0027): the sweep is what makes
    `--anonymize` a promise, and a route is the one thing in a plan that is
    nothing but addresses."""
    plan = Discovery(estate(dict(LAB)), options=Options(keep_routes=True)).run("10.99.0.11")
    kept = [
        route for device in plan.devices.values() for vrf in device.vrfs for route in vrf.routes
    ]
    assert kept  # the captures really do carry routes
    anonymous, vault = anonymize(annotate(plan), Vault(key=KEY))
    assert leaks(anonymous, vault) == []


def test_the_real_plan_is_untouched(lab_plan: Plan) -> None:
    """The real one stays on the jump host: drift compares real names (0014)."""
    anonymize(lab_plan, Vault(key=KEY))
    assert [device.name for device in lab_plan.devices.values()] == [
        "fe-01",
        "fe-04",
        "fe-03",
        "fe-02",
    ]
    assert lab_plan.run.ran_as == "tbauer"


def test_the_topology_still_reads_as_a_network(lab_plan: Plan) -> None:
    anonymous, _ = anonymize(lab_plan, Vault(key=KEY))
    assert len(anonymous.devices) == len(lab_plan.devices)
    assert len(anonymous.links) == len(lab_plan.links)
    assert {len(device.ports) for device in anonymous.devices.values()} == {26}
    assert all(link.a in anonymous.devices for link in anonymous.links)
    assert all(link.b in anonymous.devices for link in anonymous.links)
    assert [link.a_port for link in anonymous.links] == [link.a_port for link in lab_plan.links]


def test_hardware_and_fabric_facts_are_kept(lab_plan: Plan) -> None:
    anonymous, _ = anonymize(lab_plan, Vault(key=KEY))
    one = next(iter(anonymous.devices.values()))
    assert one.model == "5520-24T-FabricEngine"
    assert one.release == "9.4.0.0"
    assert one.vendor == "Extreme Networks"
    assert one.nickname.startswith("0.00.")  # a nickname is topology, not identity
    assert one.base_mac.startswith("0c:")  # the OUI stays: the vendor is on the plan
    assert one.isids


def test_identity_is_gone(lab_plan: Plan) -> None:
    anonymous, _ = anonymize(lab_plan, Vault(key=KEY))
    names = {device.name for device in anonymous.devices.values()}
    assert names == {"sw-01", "sw-02", "sw-03", "sw-04"}
    assert all(not device.serial.startswith("SIM") for device in anonymous.devices.values())
    assert anonymous.run.ran_as == "a network engineer"
    assert anonymous.run.host == "a jump host"
    assert anonymous.run.anonymized


def test_findings_still_name_the_right_devices(lab_plan: Plan) -> None:
    anonymous, _ = anonymize(lab_plan, Vault(key=KEY))
    assert anonymous.findings
    for finding in anonymous.findings:
        assert all(device_id in anonymous.devices for device_id in finding.devices)
        assert "fe-0" not in finding.title


def test_one_subnet_stays_one_subnet() -> None:
    vault = Vault(key=KEY)
    first, second = vault.address("10.99.0.11"), vault.address("10.99.0.12")
    elsewhere = vault.address("192.168.4.11")
    assert first.rsplit(".", 1)[0] == second.rsplit(".", 1)[0]
    assert first.rsplit(".", 1)[1] == "11"  # the host number is not identity
    assert elsewhere.rsplit(".", 1)[0] != first.rsplit(".", 1)[0]


def test_the_same_name_always_becomes_the_same_pseudonym() -> None:
    vault = Vault(key=KEY)
    assert vault.name("core-01.corp.example") == vault.name("CORE-01")
    assert vault.name("core-02") != vault.name("core-01")


def test_a_service_keeps_its_number_and_loses_its_name(lab_plan: Plan) -> None:
    """An I-SID is topology; what somebody called it is often the customer (0025)."""
    anonymous, _ = anonymize(lab_plan, Vault(key=KEY))
    services = [s for device in anonymous.devices.values() for s in device.services]
    assert services
    assert {s.isid for s in services} >= {20040, 30100}
    assert all(not s.name.startswith("ISID-") for s in services)
    assert all(not s.name.startswith("FAN") for s in services)
    assert all(s.name.startswith("service-") for s in services if s.name)
    # the binding itself is topology and survives, or the plan stops being true
    bound = {s.isid: s.vlan_id for s in services if s.vlan_id is not None}
    assert bound[20040] == 40


def test_the_same_service_name_always_becomes_the_same_pseudonym() -> None:
    vault = Vault(key=KEY)
    assert vault.service("Customer ACME") == vault.service("Customer ACME")
    assert vault.service("Customer ACME") != vault.service("Floor 3")
    assert vault.service("") == ""


def test_a_vrf_that_everyone_has_keeps_its_name() -> None:
    vault = Vault(key=KEY)
    assert vault.vrf("GlobalRouter") == "GlobalRouter"
    assert vault.vrf("customer-acme") == "vrf-1"


def test_a_prefix_keeps_its_length_and_the_default_route_keeps_itself() -> None:
    vault = Vault(key=KEY)
    replaced = vault.prefix("10.44.7.0/24")
    assert replaced.endswith("/24")
    assert replaced != "10.44.7.0/24"
    assert vault.prefix("0.0.0.0/0") == "0.0.0.0/0"
    assert vault.prefix("10.44.7.0/24") == replaced


def test_a_prefix_and_an_address_in_one_subnet_stay_in_one_subnet() -> None:
    """Otherwise the routing layer stops making sense after anonymising it (0019)."""
    vault = Vault(key=KEY)
    prefix = vault.prefix("10.44.7.0/24").removesuffix("/24")
    address = vault.address("10.44.7.9")
    assert prefix.rsplit(".", 1)[0] == address.rsplit(".", 1)[0]


def test_kept_routes_are_replaced_and_nothing_real_survives() -> None:
    plan = Plan(
        run=RunInfo(run_id="r", started="now"),
        devices={
            "a": Device(
                id="a",
                name="core-01",
                status=Status.READ,
                vrfs=[
                    Vrf(
                        name="customer-acme",
                        prefix_count=1,
                        routes=[Route(prefix="10.44.7.0/24", via=("10.44.7.1",))],
                    )
                ],
            )
        },
    )
    hidden, vault = anonymize(plan, Vault(key=KEY))
    route = next(iter(hidden.devices.values())).vrfs[0].routes[0]
    assert route.prefix != "10.44.7.0/24"
    assert route.via != ("10.44.7.1",)
    assert leaks(hidden, vault) == []


def test_free_text_is_scrubbed() -> None:
    plan = Plan(
        run=RunInfo(run_id="r", started="now", seed="core-01"),
        devices={
            "a": Device(
                id="a",
                name="core-01",
                mgmt_address="10.5.5.5",
                serial="SN-REAL",
                status=Status.READ,
                ports=[Port(name="1/1", description="to core-01 in room 4")],
                vrfs=[Vrf(name="acme")],
                evidence=[Evidence(source=Source.LLDP, detail="core-01 at 10.5.5.5")],
                problems=["show mlt: core-01 said no"],
            )
        },
        links=[Link(a="a", b="a", sources=(Source.LLDP,))],
    )
    anonymous, vault = anonymize(plan, Vault(key=KEY))
    device = next(iter(anonymous.devices.values()))
    assert "core-01" not in device.ports[0].description
    assert "10.5.5.5" not in device.evidence[0].detail
    assert "core-01" not in device.problems[0]
    assert device.vrfs[0].name == "vrf-1"
    assert leaks(anonymous, vault) == []


def test_an_unseen_mac_in_free_text_is_still_masked() -> None:
    """A MAC-shaped string in a sentence is identity whatever produced it."""
    vault = Vault(key=KEY)
    scrubbed = vault.scrub("fdb saw aa:bb:cc:dd:ee:ff on 1/4")
    assert "aa:bb:cc:dd:ee:ff" not in scrubbed
    assert "on 1/4" in scrubbed
