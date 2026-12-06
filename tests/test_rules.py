"""The findings, on plans built by hand and on the one the lab really produces.

Built by hand for the shapes a rule is about - two boxes with one address, a
chain with a cut vertex - because a capture of every one of those would mean
breaking a lab on purpose. The last test is the other half: the findings the
four-node lab actually yields, which is what keeps the rules honest about real
input (0010).
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Estate

from netmapper.collect import Discovery
from netmapper.model import Bundle, Device, Evidence, Link, Plan, Port, RunInfo, Source, Status
from netmapper.rules import findings, structural

LAB = {
    "10.99.0.11": "fe-9.4-gns3-lab6-fe-01",
    "10.99.0.12": "fe-9.4-gns3-lab6-fe-02",
    "10.99.0.13": "fe-9.4-gns3-lab6-fe-03",
    "10.99.0.14": "fe-9.4-gns3-lab6-fe-04",
}


def plan_of(*devices: Device, links: list[Link] | None = None) -> Plan:
    return Plan(
        run=RunInfo(run_id="test", started="now"),
        devices={device.id: device for device in devices},
        links=links or [],
    )


def switch(device_id: str, **fields: object) -> Device:
    defaults: dict[str, object] = {"name": device_id, "status": Status.READ}
    return Device(id=device_id, **{**defaults, **fields})  # type: ignore[arg-type]


def cable(a: str, b: str, *, source: Source = Source.LLDP, **fields: object) -> Link:
    return Link(a=a, b=b, sources=(source,), reported_by=(a, b), **fields)  # type: ignore[arg-type]


def rules_hit(plan: Plan) -> list[str]:
    return [finding.rule for finding in findings(plan)]


# ----------------------------------------------------------- what cannot be read


@pytest.mark.parametrize(
    ("status", "words"),
    [
        (Status.UNREACHABLE, "did not answer"),
        (Status.REFUSED, "refused the login"),
        (Status.FAILED, "could not be read"),
    ],
)
def test_a_device_that_was_not_read_says_which_way_it_failed(status: Status, words: str) -> None:
    device = switch("a", status=status, evidence=[Evidence(source=Source.LLDP, reported_by="b")])
    found = findings(plan_of(device))
    assert [f.rule for f in found] == ["unread-device"]
    assert words in found[0].title
    assert found[0].evidence == "lldp from b"  # 0005: why it is on the plan at all


def test_a_device_that_was_read_is_not_a_finding() -> None:
    assert rules_hit(plan_of(switch("a"))) == []


# ------------------------------------------------------------------- the graph


def test_a_chain_has_a_cut_vertex_and_two_bridges() -> None:
    plan = plan_of(
        switch("a"),
        switch("b"),
        switch("c"),
        links=[cable("a", "b"), cable("b", "c")],
    )
    found = findings(plan)
    assert [f.rule for f in found] == [
        "single-point-of-failure",
        "single-link-of-failure",
        "single-link-of-failure",
    ]
    assert found[0].devices == ("b",)


def test_a_triangle_has_no_single_point_of_failure() -> None:
    plan = plan_of(
        switch("a"),
        switch("b"),
        switch("c"),
        links=[cable("a", "b"), cable("b", "c"), cable("a", "c")],
    )
    assert rules_hit(plan) == []


def test_an_island_is_reported_and_the_main_segment_is_not() -> None:
    plan = plan_of(
        switch("a"),
        switch("b"),
        switch("c"),
        switch("d"),
        links=[cable("a", "b"), cable("a", "c"), cable("b", "c")],  # d has none
    )
    island = [f for f in findings(plan) if f.rule == "isolated-segment"]
    assert [f.devices for f in island] == [("d",)]


def test_a_hint_does_not_join_two_segments() -> None:
    """0005: a next hop is evidence, not a cable - and a cable is what a graph is."""
    hint = cable("a", "b", source=Source.ROUTE)
    assert not structural(hint)
    plan = plan_of(switch("a"), switch("b"), links=[hint])
    assert "isolated-segment" in rules_hit(plan)


def test_one_sided_lldp_is_noted_once() -> None:
    link = Link(a="a", b="b", a_port="1/1", sources=(Source.LLDP,), reported_by=("a",))
    found = [
        f
        for f in findings(plan_of(switch("a"), switch("b"), links=[link]))
        if f.rule == "one-sided-lldp"
    ]
    assert len(found) == 1
    assert found[0].devices == ("a", "b")
    assert "only a reports the link to b" in found[0].title


# ------------------------------------------------------------------ duplicates


def test_two_devices_on_one_address_is_critical() -> None:
    plan = plan_of(
        switch("a", mgmt_address="10.0.0.1"),
        switch("b", mgmt_address="10.0.0.1"),
    )
    found = [f for f in findings(plan) if f.rule == "duplicate-address"]
    assert found[0].severity == "critical"
    assert found[0].devices == ("a", "b")


def test_two_devices_with_one_host_name() -> None:
    plan = plan_of(switch("a", name="core-01"), switch("b", name="core-01.example.net"))
    found = [f for f in findings(plan) if f.rule == "duplicate-name"]
    assert found[0].devices == ("a", "b")


def test_two_nodes_with_one_nickname_is_critical() -> None:
    plan = plan_of(switch("a", nickname="0.00.11"), switch("b", nickname="0.00.11"))
    found = [f for f in findings(plan) if f.rule == "nickname-collision"]
    assert found[0].severity == "critical"


def test_the_worst_finding_comes_first() -> None:
    plan = plan_of(
        switch("a", mgmt_address="10.0.0.1", nickname="0.00.11"),
        switch("b", mgmt_address="10.0.0.1", nickname="0.00.11", status=Status.REFUSED),
    )
    severities = [finding.severity for finding in findings(plan)]
    assert severities == sorted(severities, key=["critical", "warning", "info"].index)


# ---------------------------------------------------------------------- fabric


def test_a_split_bundle_with_no_partner_is_critical() -> None:
    device = switch("a", bundles=[Bundle(mlt_id=20, members=("1/5",), smlt=True)])
    found = [f for f in findings(plan_of(device)) if f.rule == "smlt-without-vist"]
    assert found[0].severity == "critical"
    assert "MLT 20" in found[0].evidence


def test_a_split_bundle_with_a_partner_is_fine() -> None:
    device = switch("a", vist_peer="b", bundles=[Bundle(mlt_id=20, members=("1/5",), smlt=True)])
    assert "smlt-without-vist" not in rules_hit(plan_of(device, switch("b")))


def test_half_a_bundle_is_a_finding() -> None:
    device = switch(
        "a",
        bundles=[Bundle(mlt_id=10, members=("1/6", "1/7"))],
        ports=[Port(name="1/6", oper_up=True), Port(name="1/7", oper_up=False)],
    )
    found = [f for f in findings(plan_of(device)) if f.rule == "bundle-member-down"]
    assert "down to 1 of 2 members" in found[0].title
    assert found[0].evidence == "1/7 not up"


def test_a_bundle_that_is_entirely_down_is_not_this_finding() -> None:
    """It is the link's own problem, and saying it twice helps nobody."""
    device = switch(
        "a",
        bundles=[Bundle(mlt_id=10, members=("1/6",))],
        ports=[Port(name="1/6", oper_up=False)],
    )
    assert "bundle-member-down" not in rules_hit(plan_of(device))


# ------------------------------------------------------- against the real lab


def test_the_lab_yields_the_findings_the_lab_has(estate: Callable[..., Estate]) -> None:
    """The vIST never came up in that lab build, and both SMLT nodes say so."""
    plan = Discovery(estate(dict(LAB))).run("10.99.0.11")
    plan.findings = findings(plan)
    by_rule = {finding.rule for finding in plan.findings}
    assert "smlt-without-vist" in by_rule
    assert "duplicate-address" not in by_rule
    assert "nickname-collision" not in by_rule
    assert "isolated-segment" not in by_rule
    assert "single-point-of-failure" not in by_rule
