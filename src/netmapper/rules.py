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
nodes bind to different I-SIDs, a service with one attachment point, and a VRF
whose routes do not point where its peers' do. The I-SID ones read the
per-device bindings the snapshot carries (0025); the VRF one reads the per-VRF
summary, which is a count, a default-route flag and the next hops. That is
enough to say two peers disagree, and `--with-routes` (0027) keeps the prefixes
themselves, which is what lets the same rule name the ones a peer is missing.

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
    Vrf,
    short_name,
)

CRITICAL = "critical"
WARNING = "warning"
INFO = "info"

# Section 7 rules that need data the snapshot does not hold yet. Listed so the
# gap is visible in the code rather than only in somebody's memory.
NOT_YET: tuple[str, ...] = ()
"""What section 7 promises and the snapshot cannot feed. Nothing, now.

Kept as an empty tuple rather than deleted, because it is where the next
honest gap goes, and because an empty one is a claim worth being able to check:
every finding section 7 lists is written. Two of them need a run that kept its
routes (0027) to name prefixes rather than count them, which is a flag and not
a gap.

"An adjacency up with no I-SID on the link" was never here and will not be in
this shape: on SPB an I-SID is bound at the edge and rides the whole fabric, so
no link carries a particular service and nothing a switch reports says
otherwise. `services_attached_on_one_node` is what that concern actually looks
like in data - a service with nowhere to go.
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
    """One end sees a neighbour the other does not. LLDP off, or a one-way fault.

    Both ends have to have been read for that to mean anything. Every run has a
    border, and every device at that border reports neighbours that netmapper
    never logged in to: of course they did not report back - nobody asked them.
    Calling that a fault put a finding on the plan for every device at the edge
    of the scope, which on a bounded run is most of the findings and none of the
    problems (0038).
    """
    for link in plan.links:
        if not link.one_sided or Source.LLDP not in link.sources:
            continue
        if not all(_was_read(plan, end) for end in link.ends()):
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


def _was_read(plan: Plan, device_id: str) -> bool:
    device = plan.device(device_id)
    return device is not None and device.status is Status.READ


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


GRT = "GlobalRouter"
"""The global routing table, left out of every peer comparison below.

Every node has one, and a core carrying a full table while an edge carries a
default route is the normal shape of a network rather than a finding. An L3 VSN
is the opposite: it exists to be the same at every node that joins it.
"""

WILDLY_APART = 10
"""An order of magnitude between the smallest and largest peer of one VRF.

Peers of an L3 VSN are rarely identical - one node has a few local prefixes the
others do not - so a few percent is nothing. Ten times is not a difference in
local prefixes, it is a node that is not learning.
"""


def vrf_peers_disagree(plan: Plan) -> Iterator[Finding]:
    """A VRF whose routes do not point where its peers' do (DESIGN section 7).

    Said from what the snapshot already carries: per VRF, a count, whether
    there is a default route, and the deduplicated next hops. That catches the
    faults that actually happen - a VRF only one node has, a VRF with routes
    and nowhere to send them, a default route on some peers and not others, a
    peer whose table is empty or an order of magnitude short - and it stops
    short of naming the prefix that is missing. Naming it means carrying every
    prefix from every node, which is what `--with-routes` is for (0027).

    Only nodes that carry the VRF are compared. Nothing in a snapshot says
    which nodes *ought* to carry one, and inventing that would turn every
    deliberate two-node VSN into a finding against the other hundred and sixty.
    """
    carried: dict[str, list[tuple[Device, Vrf]]] = {}
    for device in _sorted(plan.read_devices()):
        for vrf in device.vrfs:
            carried.setdefault(vrf.name, []).append((device, vrf))

    for name, holders in sorted(carried.items()):
        if name == GRT:
            continue
        yield from _no_next_hop(plan, name, holders)
        if len(holders) == 1:
            yield from _vrf_alone(plan, name, holders[0])
            continue
        yield from _default_route_split(plan, name, holders)
        if any(vrf.routes for _, vrf in holders):
            yield from _prefixes_missing(plan, name, holders)
            yield from _prefixes_unresolved(plan, name, holders)
        else:
            yield from _counts_apart(plan, name, holders)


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
    vrf_peers_disagree,
)


def _prefixes(count: int) -> str:
    """`6 prefixes`, or `1 prefix`. A finding somebody reads aloud should read."""
    return f"{count} prefix" if count == 1 else f"{count} prefixes"


def _no_next_hop(plan: Plan, name: str, holders: list[tuple[Device, Vrf]]) -> Iterator[Finding]:
    """Prefixes in the VRF and nothing to send them to.

    True of a node on its own, so it does not need a peer to compare against:
    a routing instance with routes and no next hop forwards nothing off the
    box. Usually the VSN I-SID was never bound, or IS-IS is not redistributing.
    """
    for device, vrf in holders:
        if not vrf.prefix_count or vrf.next_hops:
            continue
        yield Finding(
            rule="vrf-has-no-next-hop",
            severity=WARNING,
            title=f"VRF {name} on {_label(plan, device.id)} has routes and no next hop",
            devices=(device.id,),
            evidence=f"{_prefixes(vrf.prefix_count)}, no next hop; "
            f"{len(holders)} nodes carry {name}"
            if len(holders) > 1
            else f"{_prefixes(vrf.prefix_count)}, no next hop",
            advice="Local prefixes only. Nothing in this VRF leaves the node.",
        )


def _vrf_alone(plan: Plan, name: str, holder: tuple[Device, Vrf]) -> Iterator[Finding]:
    """One node with a VRF nobody else has."""
    device, vrf = holder
    yield Finding(
        rule="vrf-on-one-node",
        severity=INFO,
        title=f"VRF {name} exists on {_label(plan, device.id)} only",
        devices=(device.id,),
        evidence=f"{_prefixes(vrf.prefix_count)}; no other node read carries {name}",
        advice="An L3 VSN with one member routes between its own interfaces and nothing else.",
    )


def _default_route_split(
    plan: Plan, name: str, holders: list[tuple[Device, Vrf]]
) -> Iterator[Finding]:
    """A default route some peers of one VRF have and others do not."""
    with_it = [device.id for device, vrf in holders if vrf.has_default_route]
    without = [device.id for device, vrf in holders if not vrf.has_default_route]
    if not with_it or not without:
        return
    yield Finding(
        rule="vrf-default-route-disagreement",
        severity=WARNING,
        title=f"VRF {name} has a default route on {len(with_it)} of {len(holders)} nodes",
        devices=tuple(sorted(with_it + without)),
        evidence=f"present on {_labels(plan, with_it)}; absent on {_labels(plan, without)}",
        advice="Traffic for anything unlisted leaves one way from some nodes and is dropped "
        "at the others.",
    )


NAMED_AT_MOST = 6
"""Prefixes named in one finding before it says "and N more".

A finding is an annotation on a box somebody is looking at (0013). Six fits;
four hundred is a file, and the file is the snapshot the run already wrote.
"""


def _prefixes_missing(
    plan: Plan, name: str, holders: list[tuple[Device, Vrf]]
) -> Iterator[Finding]:
    """Prefixes the peers of one VRF do not agree on - by name (0027).

    Only possible when the run was asked to keep the routes. It replaces the
    count comparison rather than adding to it: once the prefixes are here,
    "one peer is short by 300" is the same fault said worse.

    Grouped by who is missing them, not by prefix, because the useful sentence
    is "fe-04 has none of these six" and the useless one is six findings that
    each name fe-04.

    A prefix counts as one the peers have when at least half of them have it.
    Every member of an L3 VSN should learn every prefix in it, including the
    ones that are local somewhere else - but a plan is read by somebody who
    filters and redistributes on purpose, and half is the line at which "one
    node knows something" becomes "this node is the odd one out".
    """
    known: dict[str, set[str]] = {}
    for device, vrf in holders:
        for route in vrf.routes:
            known.setdefault(route.prefix, set()).add(device.id)

    everyone = {device.id for device, vrf in holders if vrf.routes}
    quorum = max(1, len(everyone) // 2)
    gaps: dict[tuple[str, ...], list[str]] = {}
    for prefix, carriers in known.items():
        missing = everyone - carriers
        if not missing or len(carriers) < quorum:
            continue
        gaps.setdefault(tuple(sorted(missing)), []).append(prefix)

    for absent, prefixes in sorted(gaps.items()):
        yield Finding(
            rule="vrf-prefixes-missing-on-peers",
            severity=WARNING,
            title=f"VRF {name} on {_labels(plan, absent)} is missing "
            f"{len(prefixes)} prefix{'' if len(prefixes) == 1 else 'es'} its peers have",
            devices=tuple(sorted(everyone)),
            evidence=_some(sorted(prefixes)),
            advice="Every node in one VSN should learn the same prefixes. Check the VSN "
            "I-SID and what IS-IS accepts there.",
        )


def _prefixes_unresolved(
    plan: Plan, name: str, holders: list[tuple[Device, Vrf]]
) -> Iterator[Finding]:
    """A prefix a node holds and cannot forward, while a peer can (0027).

    This is section 7's sentence taken literally: the route is there and points
    nowhere, so traffic for it dies at this node and lives at the next one. A
    local route is not this - its next hop is the node's own address, which is
    why `_routes` keeps local hops rather than blanking them.
    """
    resolved: dict[str, set[str]] = {}
    unresolved: dict[str, set[str]] = {}
    for device, vrf in holders:
        for route in vrf.routes:
            where = resolved if route.via else unresolved
            where.setdefault(route.prefix, set()).add(device.id)

    stuck: dict[str, list[str]] = {}
    for prefix, nodes in unresolved.items():
        if not resolved.get(prefix):
            continue
        for node in nodes:
            stuck.setdefault(node, []).append(prefix)

    for node, prefixes in sorted(stuck.items()):
        yield Finding(
            rule="vrf-prefix-unresolved",
            severity=WARNING,
            title=f"VRF {name} on {_label(plan, node)} cannot forward "
            f"{len(prefixes)} prefix{'' if len(prefixes) == 1 else 'es'} its peers can",
            devices=(node,),
            evidence=_some(sorted(prefixes)),
            advice="The route is in the table with no next hop. Traffic for it is dropped "
            "here and delivered from the peers.",
        )


def _some(items: list[str]) -> str:
    """`a, b, c and 40 more`. A finding names enough to act on, not everything."""
    shown = ", ".join(items[:NAMED_AT_MOST])
    rest = len(items) - NAMED_AT_MOST
    return f"{shown} and {rest} more" if rest > 0 else shown


def _counts_apart(plan: Plan, name: str, holders: list[tuple[Device, Vrf]]) -> Iterator[Finding]:
    """Peers of one VRF whose tables are nowhere near the same size.

    Two shapes, because they read differently to whoever is holding the plan: a
    peer with nothing at all in the VRF, and a peer an order of magnitude short
    of the rest.
    """
    counts = {device.id: vrf.prefix_count for device, vrf in holders}
    empty = sorted(node for node, count in counts.items() if not count)
    filled = sorted(node for node, count in counts.items() if count)
    if empty and filled:
        yield Finding(
            rule="vrf-empty-on-some-peers",
            severity=WARNING,
            title=f"VRF {name} is empty on {_labels(plan, empty)}",
            devices=tuple(sorted(counts)),
            evidence=f"no prefixes there; {_prefixes(max(counts.values()))} at most "
            f"elsewhere ({_labels(plan, filled)})",
            advice="The instance exists and has learned nothing. Check the VSN I-SID and "
            "whether IS-IS accepts its routes.",
        )
        return

    if len(filled) < 2:
        return
    low = min(counts[node] for node in filled)
    high = max(counts[node] for node in filled)
    if high < low * WILDLY_APART:
        return
    short = sorted(node for node in filled if counts[node] * WILDLY_APART <= high)
    yield Finding(
        rule="vrf-prefix-counts-disagree",
        severity=WARNING,
        title=f"VRF {name} holds {low} prefixes on one node and {high} on another",
        devices=tuple(sorted(counts)),
        evidence="; ".join(f"{_label(plan, node)} {counts[node]}" for node in sorted(counts))
        + f"; short on {_labels(plan, short)}",
        advice="Peers of one VSN should see nearly the same table. Which prefixes are "
        "missing is a live question - the plan keeps counts, not routes.",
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
