"""Drift: what changed since the last plan, against netmapper's own run (0014).

The last test is the one that matters. `fe-9.4-gns3-lab2-*` and
`fe-9.4-gns3-lab6-*` are the same four lab nodes before and after three cables
were added on 1/5-1/7 - and the lab was rebuilt in between, so every chassis MAC
and serial changed too. A naive diff of those two runs reports eight devices and
thirteen links. Drift reports three new cables and says the boxes were replaced.
"""

from __future__ import annotations

from collections.abc import Callable

from conftest import Estate

from netmapper.collect import Discovery
from netmapper.drift import compare
from netmapper.model import (
    Bundle,
    Device,
    Link,
    Plan,
    Route,
    RunInfo,
    Service,
    Source,
    Status,
    Vrf,
)

BuildEstate = Callable[..., Estate]
LAB2 = {f"10.99.0.1{n}": f"fe-9.4-gns3-lab2-fe-0{n}" for n in (1, 2, 3, 4)}
LAB6 = {f"10.99.0.1{n}": f"fe-9.4-gns3-lab6-fe-0{n}" for n in (1, 2, 3, 4)}


def plan_of(*devices: Device, links: list[Link] | None = None, run_id: str = "r") -> Plan:
    return Plan(
        run=RunInfo(run_id=run_id, started="now"),
        devices={device.id: device for device in devices},
        links=links or [],
    )


def switch(device_id: str, **fields: object) -> Device:
    defaults: dict[str, object] = {"name": device_id, "status": Status.READ}
    return Device(id=device_id, **{**defaults, **fields})  # type: ignore[arg-type]


def cable(a: str, b: str, a_port: str = "1/1", b_port: str = "1/1") -> Link:
    return Link(a=a, b=b, a_port=a_port, b_port=b_port, sources=(Source.LLDP,))


def kinds(before: Plan, after: Plan) -> list[str]:
    return [change.kind for change in compare(before, after).changes]


def test_two_identical_runs_are_quiet() -> None:
    plan = plan_of(switch("a"), switch("b"), links=[cable("a", "b")])
    assert compare(plan, plan).quiet


def test_a_device_that_vanished_and_one_that_appeared() -> None:
    drift = compare(plan_of(switch("a")), plan_of(switch("b")))
    assert [change.kind for change in drift.changes] == ["device-gone", "device-new"]
    assert drift.of_kind("device-gone")[0].devices == ("a",)


def test_a_box_that_joined_the_fabric_is_a_rename_not_a_replacement() -> None:
    """Its id is its management address until it has a system id (`model`)."""
    before = plan_of(switch("10.0.0.9", name="edge-1", base_mac="00:11:22:33:44:55"))
    after = plan_of(
        switch(
            "1111.2222.3333",
            name="edge-1",
            base_mac="00:11:22:33:44:55",
            system_id="1111.2222.3333",
        )
    )
    assert kinds(before, after) == ["device-renamed"]


def test_a_port_that_moved_is_one_change_not_two() -> None:
    before = plan_of(switch("a"), switch("b"), links=[cable("a", "b", "1/1", "1/1")])
    after = plan_of(switch("a"), switch("b"), links=[cable("a", "b", "1/4", "1/1")])
    drift = compare(before, after)
    assert [change.kind for change in drift.changes] == ["port-moved"]
    assert drift.changes[0].detail == "1/1/1/1 -> 1/4/1/1"


def test_a_device_that_stopped_answering() -> None:
    before = plan_of(switch("a"))
    after = plan_of(switch("a", status=Status.UNREACHABLE, problems=["no route"]))
    drift = compare(before, after)
    assert drift.of_kind("status")[0].title == "a is unreachable, was read"
    assert drift.of_kind("status")[0].detail == "no route"


def test_software_that_changed() -> None:
    before = plan_of(switch("a", release="9.4.0.0"))
    after = plan_of(switch("a", release="9.4.1.0"))
    change = compare(before, after).of_kind("software")[0]
    assert "runs 9.4.1.0" in change.title
    assert "was 9.4.0.0" in change.detail


def test_a_serial_that_changed_says_the_box_may_be_a_different_box() -> None:
    before = plan_of(switch("a", serial="SIM-1"))
    after = plan_of(switch("a", serial="SIM-2"))
    assert "replaced" in compare(before, after).of_kind("identity")[0].detail


def test_a_vist_partner_that_went_away() -> None:
    before = plan_of(switch("a", vist_peer="b", bundles=[Bundle(mlt_id=20, smlt=True)]))
    after = plan_of(switch("a", bundles=[Bundle(mlt_id=20, smlt=True)]))
    assert "no vIST partner" in compare(before, after).of_kind("fabric")[0].title


def test_prefixes_and_a_default_route() -> None:
    before = plan_of(switch("a", vrfs=[Vrf(name="blue", prefix_count=2)]))
    after = plan_of(switch("a", vrfs=[Vrf(name="blue", prefix_count=3, has_default_route=True)]))
    change = compare(before, after).of_kind("routing")[0]
    assert "3 prefixes, was 2" in change.title
    assert change.detail == "it now has a default route"


def test_kept_routes_name_the_prefixes_that_came_and_went() -> None:
    before = plan_of(switch("a", vrfs=[_vrf("10.1.0.0/24", "10.2.0.0/24")]))
    after = plan_of(switch("a", vrfs=[_vrf("10.1.0.0/24", "10.3.0.0/24")]))
    change = compare(before, after).of_kind("routing")[0]
    assert change.detail == "new: 10.3.0.0/24; gone: 10.2.0.0/24"


def test_a_vrf_whose_count_held_while_its_prefixes_changed_is_still_a_change() -> None:
    """Invisible to a summary run, which is the point of keeping the routes (0027)."""
    before = plan_of(switch("a", vrfs=[_vrf("10.1.0.0/24")]))
    after = plan_of(switch("a", vrfs=[_vrf("10.9.0.0/24")]))
    assert compare(before, after).of_kind("routing")[0].title.endswith("1 prefixes, was 1")


def _vrf(*prefixes: str) -> Vrf:
    routes = [Route(prefix=prefix, via=("b",)) for prefix in prefixes]
    return Vrf(name="blue", prefix_count=len(routes), routes=routes)


def test_an_isid_that_appeared() -> None:
    before = plan_of(switch("a", isids=(20040,)))
    after = plan_of(switch("a", isids=(20040, 30100)))
    assert compare(before, after).of_kind("fabric")[0].detail == "new: 30100"


def test_a_vlan_pointed_at_a_different_isid() -> None:
    """Invisible in the I-SID count, which is all drift could see before (0025)."""
    before = plan_of(switch("a", isids=(20040,), services=[Service(isid=20040, vlan_id=40)]))
    after = plan_of(switch("a", isids=(20040,), services=[Service(isid=20040, vlan_id=41)]))
    changes = compare(before, after).of_kind("fabric")
    assert len(changes) == 1
    assert "binds I-SID 20040 to VLAN 41" in changes[0].title
    assert changes[0].detail == "was VLAN 40"


def test_ports_taken_out_of_a_service() -> None:
    """The service is still configured, so nothing else in the plan moves."""
    before = plan_of(
        switch("a", isids=(30100,), services=[Service(isid=30100, ports=("1/8", "1/9"))])
    )
    after = plan_of(switch("a", isids=(30100,), services=[Service(isid=30100, ports=("1/8",))]))
    changes = compare(before, after).of_kind("fabric")
    assert len(changes) == 1
    assert "I-SID 30100 is on 1 ports, was 2" in changes[0].title
    assert changes[0].detail == "gone: 1/9"


def test_a_service_that_did_not_move_says_nothing() -> None:
    plan = plan_of(
        switch("a", isids=(20040,), services=[Service(isid=20040, vlan_id=40, ports=("1/4",))])
    )
    assert not compare(plan, plan_of(*plan.devices.values())).of_kind("fabric")


def test_the_lab_before_and_after_three_cables(estate: BuildEstate) -> None:
    before = Discovery(estate(dict(LAB2))).run("10.99.0.11")
    after = Discovery(estate(dict(LAB6))).run("10.99.0.11")
    drift = compare(before, after)
    counts = drift.counts()

    assert counts["link-new"] == 3  # 1/5, 1/6 and 1/7 were cabled between fe-01 and fe-02
    assert "link-gone" not in counts  # nothing was unplugged
    assert [change.detail.split(",")[0] for change in drift.of_kind("link-new")] == [
        "1/5 to 1/5",
        "1/6 to 1/6",
        "1/7 to 1/7",
    ]
    # The lab was rebuilt, so every box is a different box with the same name.
    assert counts["device-renamed"] == 4
    assert counts["identity"] == 4
    assert "device-new" not in counts
    assert "device-gone" not in counts
