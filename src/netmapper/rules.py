"""What is worth saying about a plan, as annotations on the plan itself (0013).

Findings are not a report beside the picture; they are what a node or a link is
drawn with. So each one names the devices it is about, says what the evidence
was, and - where there is one - what to do about it.

Two kinds, in the order DESIGN section 7 puts them.

*Generic*: a device that could not be read, LLDP heard from one side only, a
segment on its own, the single device or link whose loss splits the network, an
address or a host name that two boxes answer to. Table stakes, and all of them
come out of the snapshot and `graph`.

*Fabric*: the ones that actually break a Fabric Connect network. An SMLT with no
vIST partner, a bundle with a member down, a nickname collision, a VLAN two
nodes bind to different I-SIDs, and a service with one attachment point. The
last two read the per-device I-SID bindings the snapshot carries (0025). One
item of section 7's list is still unwritten - a VRF whose routes point where its
peers' do not - and it is named in `NOT_YET` rather than half-written, because a
rule that only sometimes has its input is a rule nobody trusts.

A rule is a function from a plan to findings. Adding one is one line in `RULES`.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator

from .graph import Graph
from .model import (
    SEVERITY_ORDER,
    Device,
    Finding,
    Link,
    Plan,
    Source,
    Status,
    short_name,
)

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"

# Section 7 rules that need data the snapshot does not hold yet. Listed so the
# gap is visible in the code rather than only in somebody's memory.
NOT_YET = ("a VRF whose routes point where its peers' do not",)
"""What section 7 still promises and the snapshot still cannot feed.

The VLAN/I-SID one is written (0025). "An adjacency up with no I-SID on the
link" is not, and will not be in this shape: on SPB an I-SID is bound at the
edge and rides the whole fabric, so no link carries a particular service and
nothing a switch reports says otherwise. `services_attached_on_one_node` is
what that concern actually looks like in data - a service with nowhere to go.

The VRF one needs per-prefix routing tables from every node to compare, which
is a different and much heavier snapshot than this one. Named here so the gap
is visible in the code rather than only in somebody's memory.
"""

# How a device that could not be read is reported. Unreachable is the mild one -
# a box can be off on purpose; a refused login is a plan with a hole in it that
# nobody meant to leave.
UNREAD: dict[Status, tuple[str, str, str]] = {
    Status.UNREACHABLE: (
        WARNING,
        "did not answer",
        "No ICMP and no session. It may be off, or nothing routes to it from here.",
    ),
    Status.REFUSED: (
        WARNING,
        "refused the login",
        "It answered ICMP but rejected the credentials. Everything about it on this "
        "plan comes from its neighbours.",
    ),
    Status.FAILED: (
        WARNING,
        "could not be read",
        "It answered ICMP, but no session produced output: the login did not open, "
        "or the collection broke. See the device's problems for which.",
    ),
}

Rule = Callable[[Plan], Iterable[Finding]]


def findings(plan: Plan) -> list[Finding]:
    """Every finding the rules see in this plan, worst first and stable."""
    return ordered(finding for rule in RULES for finding in rule(plan))


def annotate(plan: Plan) -> Plan:
    """Put every finding on the plan, in place: the run's own, and the rules'.

    Discovery contributes what only it knows - what the scope left unread (0012)
    - so the two sets are merged here rather than one overwriting the other.
    """
    plan.findings = ordered([*plan.findings, *findings(plan)])
    return plan


def ordered(found: Iterable[Finding]) -> list[Finding]:
    """Worst first, then by rule and title, so two runs list them the same way."""
    return sorted(
        found, key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.title, f.devices)
    )


# --------------------------------------------------------------------- generic


def unread_devices(plan: Plan) -> Iterator[Finding]:
    for device in _sorted(plan.devices.values()):
        report = UNREAD.get(device.status)
        if report is None:
            continue
        severity, what, advice = report
        yield Finding(
            rule="unread-device",
            severity=severity,
            title=f"{device.label} {what}",
            devices=(device.id,),
            evidence=_why_we_know_of(device),
            advice=advice,
        )


def one_sided_links(plan: Plan) -> Iterator[Finding]:
    """One end sees a neighbour the other does not. LLDP off, or a one-way fault."""
    for link in plan.links:
        if not link.one_sided or Source.LLDP not in link.sources:
            continue
        reporter = link.reported_by[0] if link.reported_by else ""
        other = link.other_end(reporter) if reporter else link.b
        yield Finding(
            rule="one-sided-lldp",
            severity=INFO,
            title=f"only {_label(plan, reporter)} reports the link to {_label(plan, other)}",
            devices=tuple(sorted(link.ends())),
            evidence=f"{link.port_on(reporter) or '?'} -> {_label(plan, other)}, LLDP one way",
            advice="Either the far end does not run LLDP, or it is not transmitting on that port.",
        )


def isolated_segments(plan: Plan) -> Iterator[Finding]:
    """More than one island. The biggest is the network; the rest are findings."""
    components = _graph(plan).components()
    if len(components) < 2:
        return
    islands = sorted(components, key=lambda part: (-len(part), part))[1:]
    for island in islands:
        yield Finding(
            rule="isolated-segment",
            severity=WARNING,
            title=f"{_labels(plan, island)} is not connected to the rest of the plan",
            devices=tuple(island),
            evidence=f"{len(island)} device(s), no structural link to the main segment",
            advice="Either a link is missing from the plan, or the segment really is separate.",
        )


def single_points_of_failure(plan: Plan) -> Iterator[Finding]:
    graph = _graph(plan)
    if not graph.connected():
        return  # an already split plan has nothing left to split
    for device_id in graph.articulation_points():
        device = plan.device(device_id)
        if device is None:
            continue
        yield Finding(
            rule="single-point-of-failure",
            severity=WARNING,
            title=f"{device.label} alone holds the plan together",
            devices=(device_id,),
            evidence=f"removing it splits the plan; {graph.degree(device_id)} structural links",
            advice="A second path to what sits behind it is what removes this finding.",
        )
    for a, b in graph.bridges():
        yield Finding(
            rule="single-link-of-failure",
            severity=INFO,
            title=f"one link carries everything between {_label(plan, a)} and {_label(plan, b)}",
            devices=(a, b),
            evidence="removing this link splits the plan",
            advice="An MLT or a second path removes this finding.",
        )


def duplicate_addresses(plan: Plan) -> Iterator[Finding]:
    by_address: dict[str, list[str]] = {}
    for device in _sorted(plan.devices.values()):
        for address in device.addresses:
            if address:
                by_address.setdefault(address, []).append(device.id)
    for address, owners in sorted(by_address.items()):
        if len(owners) < 2:
            continue
        yield Finding(
            rule="duplicate-address",
            severity=CRITICAL,
            title=f"{address} is on {len(owners)} devices",
            devices=tuple(owners),
            evidence=f"{address} claimed by {_labels(plan, owners)}",
            advice="Two boxes answering to one address is a routing problem waiting to happen.",
        )


def duplicate_names(plan: Plan) -> Iterator[Finding]:
    by_name: dict[str, list[str]] = {}
    for device in _sorted(plan.devices.values()):
        name = short_name(device.name)
        if name:
            by_name.setdefault(name, []).append(device.id)
    for name, owners in sorted(by_name.items()):
        if len(owners) < 2:
            continue
        yield Finding(
            rule="duplicate-name",
            severity=WARNING,
            title=f"{len(owners)} devices are called {name}",
            devices=tuple(owners),
            evidence=f"{name} on {', '.join(owners)}",
            advice="Host names are how people find a box; two of them is one too many.",
        )


# ---------------------------------------------------------------------- fabric


def nickname_collisions(plan: Plan) -> Iterator[Finding]:
    """Two nodes with one nickname. The fabric's own addressing, broken."""
    by_nickname: dict[str, list[str]] = {}
    for device in _sorted(plan.devices.values()):
        if device.nickname:
            by_nickname.setdefault(device.nickname, []).append(device.id)
    for nickname, owners in sorted(by_nickname.items()):
        if len(owners) < 2:
            continue
        yield Finding(
            rule="nickname-collision",
            severity=CRITICAL,
            title=f"nickname {nickname} is on {len(owners)} nodes",
            devices=tuple(owners),
            evidence=f"{nickname} advertised by {_labels(plan, owners)}",
            advice="A duplicate SPBM nickname breaks unicast forwarding for both nodes.",
        )


def smlt_without_a_vist(plan: Plan) -> Iterator[Finding]:
    """An SMLT is only split if there is a vIST partner to split it with."""
    for device in _sorted(plan.read_devices()):
        split = [bundle for bundle in device.bundles if bundle.smlt]
        if not split or device.vist_peer:
            continue
        ids = ", ".join(f"MLT {bundle.mlt_id}" for bundle in split)
        yield Finding(
            rule="smlt-without-vist",
            severity=CRITICAL,
            title=f"{device.label} has an SMLT but no vIST partner",
            devices=(device.id,),
            evidence=f"{ids} configured split, no vIST peer found",
            advice="Without the vIST the second half of the bundle is not there at all.",
        )


def bundles_missing_a_member(plan: Plan) -> Iterator[Finding]:
    """Half a bundle still forwards, which is why nobody notices for months."""
    for device in _sorted(plan.read_devices()):
        for bundle in device.bundles:
            down = [
                member
                for member in bundle.members
                if (port := device.port(member)) is not None and port.oper_up is False
            ]
            if not down or len(down) == len(bundle.members):
                continue  # a bundle that is entirely down is the link's own finding
            yield Finding(
                rule="bundle-member-down",
                severity=WARNING,
                title=f"{device.label} MLT {bundle.mlt_id} is down to "
                f"{len(bundle.members) - len(down)} of {len(bundle.members)} members",
                devices=(device.id,),
                evidence=f"{', '.join(down)} not up",
                advice="The bundle still forwards, so this is only visible here.",
            )


def vlan_isid_disagreements(plan: Plan) -> Iterator[Finding]:
    """Two nodes that bind one VLAN to different I-SIDs, or the reverse (0025).

    This is the fault nobody sees from one switch. Each node is internally
    consistent and its own `show i-sid` looks right; the service simply never
    joins up, because a frame leaving VLAN 40 as I-SID 20040 arrives at a node
    that puts 20041 into VLAN 40. Both directions of the mapping are checked,
    because either spelling of the mistake breaks it the same way.
    """
    by_vlan: dict[int, dict[int, list[str]]] = {}
    by_isid: dict[int, dict[int, list[str]]] = {}
    for device in _sorted(plan.read_devices()):
        for service in device.services:
            if service.vlan_id is None:
                continue
            by_vlan.setdefault(service.vlan_id, {}).setdefault(service.isid, []).append(device.id)
            by_isid.setdefault(service.isid, {}).setdefault(service.vlan_id, []).append(device.id)

    for vlan, isids in sorted(by_vlan.items()):
        if len(isids) < 2:
            continue
        yield Finding(
            rule="vlan-isid-disagreement",
            severity=CRITICAL,
            title=f"VLAN {vlan} is bound to {len(isids)} different I-SIDs",
            devices=tuple(sorted({owner for owners in isids.values() for owner in owners})),
            evidence="; ".join(
                f"I-SID {isid} on {_labels(plan, owners)}" for isid, owners in sorted(isids.items())
            ),
            advice="One VLAN, one I-SID, fabric-wide. Traffic in this VLAN does not cross.",
        )

    for isid, vlans in sorted(by_isid.items()):
        if len(vlans) < 2:
            continue
        yield Finding(
            rule="isid-vlan-disagreement",
            severity=CRITICAL,
            title=f"I-SID {isid} is bound to {len(vlans)} different VLANs",
            devices=tuple(sorted({owner for owners in vlans.values() for owner in owners})),
            evidence="; ".join(
                f"VLAN {vlan} on {_labels(plan, owners)}" for vlan, owners in sorted(vlans.items())
            ),
            advice="The two VLANs are one broadcast domain, which is rarely what was meant.",
        )


def services_attached_on_one_node(plan: Plan) -> Iterator[Finding]:
    """A service several nodes know, with something plugged in at one of them.

    An L2 VSN exists to carry traffic between places. One attachment point
    means there is nowhere for that traffic to go - the far end was never
    configured, or its ports were moved and nobody removed the service.

    A service attached nowhere is left alone: that is unused configuration, a
    different and much milder thing, and it is also what every platform-
    reserved I-SID looks like (onboarding, FAN), which would be pure noise.
    """
    known: dict[int, list[str]] = {}
    attached: dict[int, list[str]] = {}
    named: dict[int, str] = {}
    for device in _sorted(plan.read_devices()):
        for service in device.services:
            known.setdefault(service.isid, []).append(device.id)
            named.setdefault(service.isid, service.name)
            if service.attached:
                attached.setdefault(service.isid, []).append(device.id)

    for isid, owners in sorted(known.items()):
        here = attached.get(isid, [])
        if len(owners) < 2 or len(here) != 1:
            continue
        holder = plan.device(here[0])
        bound = next((s for s in holder.services if s.isid == isid), None) if holder else None
        where = ", ".join(
            (
                *(bound.ports if bound else ()),
                *(f"MLT {mlt}" for mlt in (bound.mlts if bound else ())),
            )
        )
        label = f"I-SID {isid}" + (f" ({named[isid]})" if named.get(isid) else "")
        yield Finding(
            rule="service-attached-on-one-node",
            severity=INFO,
            title=f"{label} is attached on {_labels(plan, here)} only",
            devices=tuple(sorted(owners)),
            evidence=f"{where or 'attached'} on one node; {len(owners)} nodes carry the service",
            advice="Nothing can reach anything through a service with one attachment point.",
        )


RULES: tuple[Rule, ...] = (
    unread_devices,
    one_sided_links,
    isolated_segments,
    single_points_of_failure,
    duplicate_addresses,
    duplicate_names,
    nickname_collisions,
    smlt_without_a_vist,
    bundles_missing_a_member,
    vlan_isid_disagreements,
    services_attached_on_one_node,
)


# ---------------------------------------------------------------------- helpers


def structural(link: Link) -> bool:
    """A link the topology actually hangs on.

    A next hop or a MAC seen somewhere is evidence (0005), not a cable, and
    letting hints into the graph would hide the single point of failure that
    the structural links do have.
    """
    return any(source.authoritative or source is Source.LLDP for source in link.sources)


def _graph(plan: Plan) -> Graph:
    return Graph.of(
        plan.devices,
        ((link.a, link.b) for link in plan.links if structural(link)),
    )


def _sorted(devices: Iterable[Device]) -> list[Device]:
    return sorted(devices, key=lambda device: device.id)


def _label(plan: Plan, device_id: str) -> str:
    device = plan.device(device_id)
    return device.label if device else device_id


def _labels(plan: Plan, device_ids: Iterable[str]) -> str:
    return ", ".join(_label(plan, device_id) for device_id in device_ids)


def _why_we_know_of(device: Device) -> str:
    """What put an unreadable device on the plan in the first place (0005)."""
    if device.evidence:
        return "; ".join(evidence.describe() for evidence in device.evidence[:3])
    return f"dialled at {device.mgmt_address}" if device.mgmt_address else "no evidence recorded"
