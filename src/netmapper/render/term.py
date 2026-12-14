"""The terminal views: the run summary, `find`, `drift` and one device in detail.

The terminal stopped being the way to look at topology when 0013 made the plan
the product - a picture of 150 nodes is not a thing a terminal does well. What it
is still the best place for is the three answers you want *while* you are at a
prompt: did the run get everything, what changed, and where is this MAC.

Plain text, no colour and no box-drawing characters. This output gets pasted into
a ticket and read over a remote session on a Windows jump host, and both of those
are places where ANSI and Unicode go wrong. `rich` is available in this estate
(0018) and is deliberately not used here for that reason.

Every function returns a string. Nothing here prints, so all of it is testable.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..drift import Drift
from ..layers import guessed_role, speed_word
from ..locate import Answer
from ..model import Device, Finding, Plan, RunInfo, Status
from ..scope import Candidate
from ..site import Placement

INDENT = "  "
SEVERITY_MARK = {"critical": "!!", "warning": " !", "info": "  "}


def summary(plan: Plan, placement: Placement | None = None) -> str:
    """What the run got, how it is grouped, and what is worth knowing about it."""
    lines = [
        f"plan {plan.run.run_id}   seed {plan.run.seed or 'unknown'}",
        _counts_line(plan),
    ]
    if plan.run.anonymized:
        lines.append("anonymised: names, addresses and serials are pseudonyms")
    lines.append("")
    lines.extend(_groups(plan, placement))
    if plan.findings:
        lines.append("")
        lines.extend(findings(plan.findings))
    return "\n".join(lines)


def _counts_line(plan: Plan) -> str:
    counts = plan.run.counts
    read = counts.get("read", 0)
    total = counts.get("devices", len(plan.devices))
    parts = [f"{total} devices", f"{read} read", f"{len(plan.links)} links"]
    unread = [
        f"{counts[key]} {key}"
        for key in ("unreachable", "refused", "failed", "seen")
        if counts.get(key)
    ]
    return "   ".join([*parts, *unread])


def _groups(plan: Plan, placement: Placement | None) -> list[str]:
    """Devices by site, which is the first useful screen at 150 nodes (0012)."""
    if placement is None:
        return _device_lines(sorted(plan.devices.values(), key=lambda d: d.label.lower()))
    lines: list[str] = []
    for group in placement.groups:
        members = [plan.devices[i] for i in group.members if i in plan.devices]
        if not members:
            continue
        lines.append(f"{group.label}  ({len(members)})")
        lines.extend(
            INDENT + line for line in _device_lines(sorted(members, key=lambda d: d.label.lower()))
        )
        lines.append("")
    return lines[:-1] if lines else lines


def _device_lines(devices: Sequence[Device]) -> list[str]:
    width = max((len(device.label) for device in devices), default=0)
    return [f"{device.label:<{width}}  {_device_words(device)}".rstrip() for device in devices]


def _device_words(device: Device) -> str:
    if device.status is not Status.READ:
        known = guessed_role(device) or device.vendor or device.model or device.description
        return f"{device.status}{' - ' + known if known else ''}"
    parts = [device.model, device.release]
    if device.nickname:
        parts.append(f"nick {device.nickname}")
    if device.isids:
        parts.append(f"{len(device.isids)} I-SIDs")
    if len(device.vrfs) > 1:
        parts.append(f"{len(device.vrfs)} VRFs")
    return "  ".join(part for part in parts if part)


def findings(found: Iterable[Finding]) -> list[str]:
    """Worst first, two lines each. The mark is readable without colour."""
    lines = []
    for finding in found:
        mark = SEVERITY_MARK.get(finding.severity, "  ")
        lines.append(f"{mark} {finding.title}")
        if finding.evidence:
            lines.append(f"     {finding.evidence}")
    return lines or ["   nothing worth reporting"]


def device_detail(plan: Plan, device: Device) -> str:
    """One device, everything known about it and why (0005)."""
    lines = [
        f"{device.label}   {device.id}",
        f"status      {device.status}   role {device.role}   platform {device.platform or '?'}",
    ]
    for label, value in (
        ("model", f"{device.model} {device.release}".strip()),
        ("serial", device.serial),
        ("uptime", device.uptime),
        ("addresses", ", ".join(device.addresses)),
        ("site/area", " / ".join(part for part in (device.site, device.area) if part)),
        ("fabric", _fabric_words(device)),
    ):
        if value:
            lines.append(f"{label:<11} {value}")

    if device.services:
        lines.append("")
        lines.append("services")
        lines.extend(f"{INDENT}{line}" for line in _service_lines(device))
    if device.vrfs:
        lines.append("")
        lines.append("VRFs")
        lines.extend(
            f"{INDENT}{vrf.name:<16} {vrf.prefix_count} "
            f"prefix{'' if vrf.prefix_count == 1 else 'es'}"
            f"{'   default route' if vrf.has_default_route else ''}"
            f"{'   routes kept' if vrf.routes else ''}"
            for vrf in device.vrfs
        )
    links = plan.links_of(device.id)
    if links:
        lines.append("")
        lines.append("links")
        for link in links:
            other = plan.device(link.other_end(device.id))
            sources = ", ".join(str(source) for source in link.sources)
            lines.append(
                f"{INDENT}{link.port_on(device.id) or '?':<8} "
                f"{(other.label if other else link.other_end(device.id)):<20} "
                f"{speed_word(link.speed_mbps):<4} {sources}"
            )
    if device.evidence:
        lines.append("")
        lines.append("why it is on the plan")
        lines.extend(
            f"{INDENT}{item.describe()}: {item.detail}".rstrip(": ") for item in device.evidence
        )
    if device.problems:
        lines.append("")
        lines.append("what did not work")
        lines.extend(f"{INDENT}{problem}" for problem in device.problems)
    return "\n".join(lines)


def _service_lines(device: Device) -> list[str]:
    """One line per I-SID: what it is, its VLAN, and what is attached here.

    An attachment is the point - an I-SID with nothing in it on this node is
    carried, not served - so the ports and MLTs are the right-hand column and a
    service with none says so.
    """
    lines = []
    for service in device.services:
        vlan = f"VLAN {service.vlan_id}" if service.vlan_id is not None else ""
        here = ", ".join((*service.ports, *(f"MLT {mlt}" for mlt in service.mlts)))
        lines.append(
            f"{service.isid:<10} {service.kind:<6} {vlan:<9} "
            f"{here or 'nothing attached here'}   {service.name}".rstrip()
        )
    return lines


def _fabric_words(device: Device) -> str:
    parts = []
    if device.system_id:
        parts.append(device.system_id)
    if device.nickname:
        parts.append(f"nickname {device.nickname}")
    if device.vist_peer:
        parts.append(f"vIST with {device.vist_peer}")
    if device.isids:
        parts.append(f"{len(device.isids)} I-SIDs")
    return "   ".join(parts)


def drift_report(drift: Drift) -> str:
    """What changed, grouped by kind, in the order a reader wants it."""
    header = f"drift {drift.previous_run} -> {drift.current_run}"
    # What was passed over, before what was found: a reader who is about to be
    # told that nothing changed should already know which run that is against.
    passed = [f"{INDENT}skipped {run_id}: {why}" for run_id, why in drift.skipped]
    if drift.quiet:
        return "\n".join([header, *passed, f"{INDENT}nothing changed"])
    lines = [header, *passed, ""]
    for change in drift.changes:
        lines.append(f"[{change.kind}] {change.title}")
        if change.detail:
            lines.append(f"{INDENT}{change.detail}")
    lines.append("")
    lines.append("   ".join(f"{count} {kind}" for kind, count in sorted(drift.counts().items())))
    return "\n".join(lines)


def find_answer(answer: Answer) -> str:
    """Where it is, how we got there, and what each switch said on the way (0008)."""
    lines = [f"find {answer.reference}"]
    if answer.mac:
        lines.append(f"MAC {answer.mac}{'   ' + answer.ip_address if answer.ip_address else ''}")
    for sighting in answer.sightings:
        where = f"{sighting.device_label} port {sighting.port or '?'}"
        what = []
        if sighting.vlan_id is not None:
            what.append(f"VLAN {sighting.vlan_id}")
        if sighting.isid is not None:
            what.append(f"I-SID {sighting.isid}")
        if not sighting.learned_locally:
            what.append(f"behind {sighting.via_tunnel or 'the fabric'}")
        lines.append(f"{'->' if sighting.learned_locally else '  '} {where}   {'  '.join(what)}")
    if not answer.found:
        lines.append("not found")
    if answer.asked:
        lines.append("")
        lines.append(f"asked: {', '.join(answer.asked)}")
    if answer.notes:
        lines.extend(f"{INDENT}{note}" for note in answer.notes)
    return "\n".join(lines)


def runs(stored: Sequence[RunInfo], base: str) -> str:
    """The stored runs, with what tells one from another.

    A bare list of timestamps was enough while a person made every run by hand.
    Once a scheduler makes most of them, the questions are "which of these is
    the audit", "which one did not finish" and "which of these is comparable" -
    so the trigger, the label and an incomplete marker are on the line.
    """
    if not stored:
        return f"no runs under {base}"
    lines = [f"runs under {base}"]
    for info in stored:
        parts = [info.run_id]
        if info.trigger != "manual":
            parts.append(info.trigger)
        if info.label:
            parts.append(f'"{info.label}"')
        if not info.complete:
            parts.append(f"incomplete: {info.stopped}")
        if info.continued_from:
            parts.append(f"continued from {info.continued_from}")
        lines.append(f"{INDENT}{'   '.join(parts)}")
    lines.append("")
    lines.append(f"latest: {stored[-1].run_id}")
    return "\n".join(lines)


def dial_plan(candidates: Sequence[Candidate], findings: Sequence[Finding]) -> str:
    """What a real run would log in to, from one session's worth of knowledge.

    The point of `--dry-run`: the list is produced by the code that would do the
    dialling, so narrowing the scope and running it again is a cheap, honest
    loop - one login per attempt - until the list is the one you meant (0036).
    """
    lines = ["", f"a real run would log in to {len(candidates)} device(s) next:"]
    if not candidates:
        lines.append(f"{INDENT}nothing - the seed is as far as this scope goes")
    for why, group in _by_reason(candidates):
        lines.append("")
        lines.append(f"{INDENT}{len(group)} because {why}")
        for candidate in group:
            what = "  ".join(
                part
                for part in (candidate.role, candidate.platform, f"{candidate.hops} hop(s) out")
                if part
            )
            lines.append(f"{INDENT}{INDENT}{candidate.label:<28} {candidate.address:<16} {what}")
    left_out = [finding for finding in findings if finding.rule == "out-of-scope"]
    if left_out:
        lines.append("")
        lines.append("and would leave out:")
        lines.extend(f"{INDENT}{finding.title}" for finding in left_out)
    lines.append("")
    lines.append("no files were written. Drop --dry-run to do it, or narrow it first:")
    lines.append(f"{INDENT}--scope seed|fabric|site   --depth N   --dial-only PATTERN   --for 5m")
    return "\n".join(lines)


def _by_reason(candidates: Sequence[Candidate]) -> list[tuple[str, list[Candidate]]]:
    grouped: dict[str, list[Candidate]] = {}
    for candidate in sorted(candidates, key=lambda c: (c.why, c.hops, c.label)):
        grouped.setdefault(candidate.why, []).append(candidate)
    return sorted(grouped.items())
