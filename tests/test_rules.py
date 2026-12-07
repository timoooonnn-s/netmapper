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
from netmapper.model import (
    Bundle,
    Device,
    Evidence,
    Link,
    Plan,
    Port,
    Route,
    RunInfo,
    Service,
    Source,
    Status,
    Vrf,
)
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


# -------------------------------------------------------------------- services


def test_one_vlan_bound_to_two_isids_is_critical() -> None:
    """The fault nobody sees from one switch: each node looks right on its own."""
    plan = plan_of(
        switch("a", services=[Service(isid=20040, vlan_id=40, ports=("1/4",))]),
        switch("b", services=[Service(isid=20041, vlan_id=40, ports=("1/4",))]),
    )
    found = [f for f in findings(plan) if f.rule == "vlan-isid-disagreement"]
    assert len(found) == 1
    assert found[0].severity == "critical"
    assert "VLAN 40" in found[0].title
    assert "I-SID 20040 on a" in found[0].evidence
    assert set(found[0].devices) == {"a", "b"}


def test_one_isid_bound_to_two_vlans_is_critical() -> None:
    """The same mistake spelled the other way round, and it breaks the same way."""
    plan = plan_of(
        switch("a", services=[Service(isid=20040, vlan_id=40)]),
        switch("b", services=[Service(isid=20040, vlan_id=41)]),
    )
    found = [f for f in findings(plan) if f.rule == "isid-vlan-disagreement"]
    assert len(found) == 1
    assert "I-SID 20040" in found[0].title
    assert "VLAN 41 on b" in found[0].evidence


def test_a_fabric_that_agrees_says_nothing() -> None:
    plan = plan_of(
        switch("a", services=[Service(isid=20040, vlan_id=40, ports=("1/4",))]),
        switch("b", services=[Service(isid=20040, vlan_id=40, ports=("1/9",))]),
    )
    assert "vlan-isid-disagreement" not in rules_hit(plan)
    assert "service-attached-on-one-node" not in rules_hit(plan)


def test_a_service_with_one_attachment_point_has_nowhere_to_go() -> None:
    plan = plan_of(
        switch("a", services=[Service(isid=30100, name="ISID-30100", ports=("1/8", "1/9"))]),
        switch("b", services=[Service(isid=30100, name="ISID-30100")]),
    )
    found = [f for f in findings(plan) if f.rule == "service-attached-on-one-node"]
    assert len(found) == 1
    assert found[0].severity == "info"
    assert "I-SID 30100 (ISID-30100)" in found[0].title
    assert "1/8, 1/9" in found[0].evidence
    assert set(found[0].devices) == {"a", "b"}


def test_an_mlt_counts_as_an_attachment() -> None:
    plan = plan_of(
        switch("a", services=[Service(isid=20060, vlan_id=60, mlts=(20,))]),
        switch("b", services=[Service(isid=20060, vlan_id=60, mlts=(20,))]),
    )
    assert "service-attached-on-one-node" not in rules_hit(plan)


def test_a_service_attached_nowhere_is_left_alone() -> None:
    """Unused configuration is a milder thing - and every reserved I-SID looks like it."""
    plan = plan_of(
        switch("a", services=[Service(isid=16777001, name="FAN-ISID")]),
        switch("b", services=[Service(isid=16777001, name="FAN-ISID")]),
    )
    assert "service-attached-on-one-node" not in rules_hit(plan)


def test_a_service_only_one_node_knows_is_not_this_finding() -> None:
    """Nobody else carries it, so there is no far end that was meant to exist."""
    plan = plan_of(
        switch("a", services=[Service(isid=30100, ports=("1/8",))]),
        switch("b"),
    )
    assert "service-attached-on-one-node" not in rules_hit(plan)


def test_a_device_nobody_read_cannot_disagree_about_anything() -> None:
    """Its services are unknown, not empty - absence of data is not a fault (0005)."""
    plan = plan_of(
        switch("a", services=[Service(isid=20040, vlan_id=40, ports=("1/4",))]),
        Device(id="b", name="b", status=Status.UNREACHABLE),
    )
    assert "service-attached-on-one-node" not in rules_hit(plan)


# ------------------------------------------------------------------- VRF peers


def test_a_vrf_with_routes_and_no_next_hop_is_a_warning() -> None:
    plan = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=4, next_hops=("b",))]),
        switch("b", vrfs=[Vrf(name="blue", prefix_count=4)]),
    )
    found = [f for f in findings(plan) if f.rule == "vrf-has-no-next-hop"]
    assert [f.devices for f in found] == [("b",)]
    assert found[0].severity == "warning"
    assert "4 prefixes, no next hop" in found[0].evidence


def test_the_global_router_is_never_compared_against_its_peers() -> None:
    """A core with a full table and an edge with six routes is a network, not a fault."""
    plan = plan_of(
        switch("a", vrfs=[Vrf(name="GlobalRouter", prefix_count=9000, next_hops=("b",))]),
        switch("b", vrfs=[Vrf(name="GlobalRouter", prefix_count=6, has_default_route=True)]),
    )
    assert [f for f in findings(plan) if f.rule.startswith("vrf-")] == []


def test_a_vrf_only_one_node_carries_is_reported_once() -> None:
    plan = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=3, next_hops=("x",))]),
        switch("b", vrfs=[Vrf(name="red", prefix_count=3, next_hops=("x",))]),
    )
    found = [f for f in findings(plan) if f.rule == "vrf-on-one-node"]
    assert sorted(f.devices for f in found) == [("a",), ("b",)]
    assert all(f.severity == "info" for f in found)


def test_a_default_route_some_peers_have_and_others_do_not() -> None:
    plan = plan_of(
        switch(
            "a", vrfs=[Vrf(name="blue", prefix_count=9, has_default_route=True, next_hops=("b",))]
        ),
        switch("b", vrfs=[Vrf(name="blue", prefix_count=9, next_hops=("a",))]),
        switch("c", vrfs=[Vrf(name="blue", prefix_count=9, next_hops=("a",))]),
    )
    found = [f for f in findings(plan) if f.rule == "vrf-default-route-disagreement"]
    assert len(found) == 1
    assert found[0].devices == ("a", "b", "c")
    assert "1 of 3" in found[0].title


def test_a_vrf_empty_on_one_peer_and_full_on_the_rest() -> None:
    plan = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=40, next_hops=("b",))]),
        switch("b", vrfs=[Vrf(name="blue", prefix_count=40, next_hops=("a",))]),
        switch("c", vrfs=[Vrf(name="blue")]),
    )
    hit = [f for f in findings(plan) if f.rule.startswith("vrf-")]
    assert [f.rule for f in hit] == ["vrf-empty-on-some-peers"]
    assert "c" in hit[0].title


def test_peers_an_order_of_magnitude_apart_are_reported_and_near_ones_are_not() -> None:
    """A few local prefixes is the normal difference. Ten times is a node not learning."""
    close = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=40, next_hops=("b",))]),
        switch("b", vrfs=[Vrf(name="blue", prefix_count=37, next_hops=("a",))]),
    )
    assert "vrf-prefix-counts-disagree" not in rules_hit(close)

    apart = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=400, next_hops=("b",))]),
        switch("b", vrfs=[Vrf(name="blue", prefix_count=4, next_hops=("a",))]),
    )
    found = [f for f in findings(apart) if f.rule == "vrf-prefix-counts-disagree"]
    assert len(found) == 1
    assert found[0].title.endswith("4 prefixes on one node and 400 on another")
    assert "short on b" in found[0].evidence


def test_a_peer_that_was_not_read_is_not_counted_as_a_peer() -> None:
    """And the finding says so, rather than claiming the VRF is really alone.

    A box that refused the login still carries whatever it carries (0005).
    Comparing against a blank would invent a disagreement, so it is left out
    and the evidence is worded for somebody who can see the hole in the plan.
    """
    plan = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=9, next_hops=("b",))]),
        Device(id="b", name="b", status=Status.REFUSED, vrfs=[Vrf(name="blue")]),
    )
    found = [f for f in findings(plan) if f.rule.startswith("vrf-")]
    assert [f.rule for f in found] == ["vrf-on-one-node"]
    assert found[0].evidence.endswith("no other node read carries blue")


def vrf(name: str, *prefixes: str, via: str = "x") -> Vrf:
    """A VRF carrying named prefixes, as `--with-routes` stores them (0027)."""
    routes = [Route(prefix=prefix, via=(via,) if via else ()) for prefix in prefixes]
    return Vrf(
        name=name,
        prefix_count=len(routes),
        next_hops=(via,) if via else (),
        routes=routes,
    )


def test_a_peer_missing_prefixes_is_named_with_them_when_the_routes_are_kept() -> None:
    plan = plan_of(
        switch("a", vrfs=[vrf("blue", "10.1.0.0/24", "10.2.0.0/24", "10.3.0.0/24")]),
        switch("b", vrfs=[vrf("blue", "10.1.0.0/24", "10.2.0.0/24", "10.3.0.0/24")]),
        switch("c", vrfs=[vrf("blue", "10.1.0.0/24")]),
    )
    found = [f for f in findings(plan) if f.rule == "vrf-prefixes-missing-on-peers"]
    assert len(found) == 1
    assert found[0].title == "VRF blue on c is missing 2 prefixes its peers have"
    assert found[0].evidence == "10.2.0.0/24, 10.3.0.0/24"


def test_missing_prefixes_are_grouped_by_who_is_missing_them() -> None:
    """One sentence per node with a gap, not one per prefix."""
    plan = plan_of(
        switch("a", vrfs=[vrf("blue", "10.1.0.0/24", "10.2.0.0/24", "10.3.0.0/24")]),
        switch("b", vrfs=[vrf("blue", "10.1.0.0/24", "10.2.0.0/24", "10.3.0.0/24")]),
        switch("c", vrfs=[vrf("blue", "10.1.0.0/24")]),
        switch("d", vrfs=[vrf("blue", "10.1.0.0/24")]),
    )
    found = [f for f in findings(plan) if f.rule == "vrf-prefixes-missing-on-peers"]
    assert len(found) == 1
    assert found[0].title.startswith("VRF blue on c, d is missing 2 prefixes")


def test_a_finding_names_six_prefixes_and_counts_the_rest() -> None:
    many = [f"10.{n}.0.0/24" for n in range(20)]
    plan = plan_of(
        switch("a", vrfs=[vrf("blue", *many)]),
        switch("b", vrfs=[vrf("blue", *many)]),
        switch("c", vrfs=[vrf("blue", many[0])]),
    )
    found = next(f for f in findings(plan) if f.rule == "vrf-prefixes-missing-on-peers")
    assert found.evidence.endswith("and 13 more")
    assert len(found.evidence.split(", ")) == 6


def test_the_counts_rule_gives_way_to_the_prefixes_rule() -> None:
    """Two rules saying the same thing twice is how a findings list stops being read."""
    plan = plan_of(
        switch("a", vrfs=[vrf("blue", *[f"10.{n}.0.0/24" for n in range(40)])]),
        switch("b", vrfs=[vrf("blue", "10.0.0.0/24")]),
    )
    hit = [f.rule for f in findings(plan) if f.rule.startswith("vrf-")]
    assert hit == ["vrf-prefixes-missing-on-peers"]


def test_a_prefix_one_node_cannot_forward_while_its_peers_can() -> None:
    plan = plan_of(
        switch("a", vrfs=[vrf("blue", "10.1.0.0/24", via="b")]),
        switch(
            "b",
            vrfs=[
                Vrf(
                    name="blue",
                    prefix_count=1,
                    next_hops=("a",),
                    routes=[Route(prefix="10.1.0.0/24")],
                )
            ],
        ),
    )
    found = [f for f in findings(plan) if f.rule == "vrf-prefix-unresolved"]
    assert [f.devices for f in found] == [("b",)]
    assert found[0].title == "VRF blue on b cannot forward 1 prefix its peers can"


def test_a_prefix_nobody_can_forward_is_not_a_peer_disagreement() -> None:
    """It is the same hole at both ends. `vrf-has-no-next-hop` already says so."""
    plan = plan_of(
        switch("a", vrfs=[Vrf(name="blue", prefix_count=1, routes=[Route(prefix="10.1.0.0/24")])]),
        switch("b", vrfs=[Vrf(name="blue", prefix_count=1, routes=[Route(prefix="10.1.0.0/24")])]),
    )
    hit = [f.rule for f in findings(plan) if f.rule.startswith("vrf-")]
    assert "vrf-prefix-unresolved" not in hit
    assert hit.count("vrf-has-no-next-hop") == 2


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

    # Real service data, read from `show i-sid` on all four nodes: the VLAN to
    # I-SID mapping agrees everywhere, and two services have customer ports at
    # one end only (0025).
    assert "vlan-isid-disagreement" not in by_rule
    assert "isid-vlan-disagreement" not in by_rule
    lonely = {
        isid
        for finding in plan.findings
        if finding.rule == "service-attached-on-one-node"
        for isid in (int(finding.title.split()[1]),)
    }
    assert lonely == {20030, 30100}

    # The L3 VSN in that lab is real and half-finished: `blue` is on fe-03 and
    # fe-04, and fe-04's copy has a prefix and nothing to send it to. This is
    # the last of section 7's list, said from the counts and next hops the
    # snapshot already carries.
    vrf_hits = {finding.rule for finding in plan.findings if finding.rule.startswith("vrf-")}
    assert vrf_hits == {"vrf-has-no-next-hop"}
    no_hop = next(f for f in plan.findings if f.rule == "vrf-has-no-next-hop")
    assert no_hop.title.startswith("VRF blue on ")
    assert "fe-04" in no_hop.title
    assert "1 prefix," in no_hop.evidence
