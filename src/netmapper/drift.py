"""What changed since the last plan (0013), against netmapper's own previous run.

Not against a DCIM export, not against a spreadsheet: against the last run this
tool made (0014). That makes drift worth exactly what the habit of running
netmapper is worth, which is the honest trade 0021 accepted when it ruled out
unattended runs.

The comparison is deliberately shallow and deliberately specific. Shallow,
because a diff of two JSON files is not a report anybody reads; specific,
because the four things that matter are a device that appeared or vanished, a
link that appeared or vanished, software that changed, and a port that moved -
and a port that moved is the one a naive diff gets wrong, reporting it as one
link lost and another found.

Nothing here is a judgement. A change is a change; whether it was meant is what
the person reading it knows and the tool does not.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field, replace

from .model import Device, Link, Plan, Status, Vrf, short_name

# What a change is about, in the order a report should present it.
KIND_ORDER = (
    "device-gone",
    "device-new",
    "device-renamed",
    "status",
    "software",
    "identity",
    "link-gone",
    "link-new",
    "port-moved",
    "fabric",
    "routing",
)


@dataclass(frozen=True)
class Change:
    """One difference, named so it reads as a sentence in a terminal."""

    kind: str
    title: str
    detail: str = ""
    devices: tuple[str, ...] = ()

    @property
    def order(self) -> tuple[int, str, str]:
        index = KIND_ORDER.index(self.kind) if self.kind in KIND_ORDER else len(KIND_ORDER)
        return (index, self.title, self.detail)


@dataclass
class Drift:
    """Two runs, and everything that is different between them."""

    previous_run: str
    current_run: str
    changes: list[Change] = field(default_factory=list)
    # Earlier runs that were not used as the baseline, and why - from
    # `store.Baseline`. Carried on the report so that "compared against the run
    # before last" is never something a reader has to work out for themselves.
    skipped: tuple[tuple[str, str], ...] = ()

    @property
    def quiet(self) -> bool:
        return not self.changes

    def of_kind(self, kind: str) -> list[Change]:
        return [change for change in self.changes if change.kind == kind]

    def counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for change in self.changes:
            counts[change.kind] = counts.get(change.kind, 0) + 1
        return counts


def compare(previous: Plan, current: Plan, *, skipped: tuple[tuple[str, str], ...] = ()) -> Drift:
    """Everything that changed from `previous` to `current`, in reading order.

    `skipped` is passed through from whoever chose the baseline, so the report
    can say which runs were passed over and why (`store.baseline_for`).
    """
    pairs, gone, new = _match_devices(previous, current)
    # A device whose id changed takes its links with it: without this, one
    # unchanged cable is reported as one link lost and one link found.
    renaming = {old.id: now.id for old, now in pairs if old.id != now.id}
    changes = [
        *_devices_gone(gone),
        *_devices_new(new),
        *_device_changes(pairs),
        *_link_changes(previous, current, renaming),
    ]
    changes.sort(key=lambda change: change.order)
    return Drift(
        previous_run=previous.run.run_id,
        current_run=current.run.run_id,
        changes=changes,
        skipped=skipped,
    )


# ------------------------------------------------------------------- devices


def _match_devices(
    previous: Plan, current: Plan
) -> tuple[list[tuple[Device, Device]], list[Device], list[Device]]:
    """Pair up the two runs' devices: by id, then by chassis MAC, then by name.

    A device's id is its system id where it has one and its management address
    where it does not (`model`), so a box that joined the fabric between two runs
    changes id. Matching it on its MAC afterwards turns "one gone, one new" into
    the rename it actually was.
    """
    pairs = [
        (previous.devices[device_id], current.devices[device_id])
        for device_id in sorted(set(previous.devices) & set(current.devices))
    ]
    gone = [previous.devices[i] for i in sorted(set(previous.devices) - set(current.devices))]
    new = [current.devices[i] for i in sorted(set(current.devices) - set(previous.devices))]

    for handle in (lambda device: device.base_mac, lambda device: short_name(device.name)):
        by_handle = {handle(device): device for device in new if handle(device)}
        for old in list(gone):
            match = by_handle.get(handle(old))
            if handle(old) and match is not None:
                pairs.append((old, match))
                gone.remove(old)
                new.remove(match)
    return pairs, gone, new


def _devices_gone(gone: Iterable[Device]) -> Iterator[Change]:
    for device in gone:
        yield Change(
            kind="device-gone",
            title=f"{device.label} is not on this plan",
            detail=f"it was {device.status} last time, as {device.id}",
            devices=(device.id,),
        )


def _devices_new(new: Iterable[Device]) -> Iterator[Change]:
    for device in new:
        yield Change(
            kind="device-new",
            title=f"{device.label} is new on this plan",
            detail=f"{device.model or 'unknown model'}, {device.status}, as {device.id}",
            devices=(device.id,),
        )


def _device_changes(pairs: Iterable[tuple[Device, Device]]) -> Iterator[Change]:
    for old, now in pairs:
        if old.id != now.id:
            yield Change(
                kind="device-renamed",
                title=f"{now.label} is now {now.id}",
                detail=f"it was {old.id}; matched on its chassis MAC or host name",
                devices=(now.id,),
            )
        if short_name(old.name) != short_name(now.name) and old.name and now.name:
            yield Change(
                kind="device-renamed",
                title=f"{old.name} is now called {now.name}",
                devices=(now.id,),
            )
        if old.status is not now.status:
            yield Change(
                kind="status",
                title=f"{now.label} is {now.status}, was {old.status}",
                detail=now.problems[0] if now.problems else "",
                devices=(now.id,),
            )
        if old.release != now.release and now.status is Status.READ:
            yield Change(
                kind="software",
                title=f"{now.label} runs {now.release or 'an unknown release'}",
                detail=f"was {old.release or 'unknown'}",
                devices=(now.id,),
            )
        yield from _identity_changes(old, now)
        yield from _fabric_changes(old, now)
        yield from _routing_changes(old, now)


def _identity_changes(old: Device, now: Device) -> Iterator[Change]:
    for what, before, after in (
        ("model", old.model, now.model),
        ("serial", old.serial, now.serial),
    ):
        if before and after and before != after:
            yield Change(
                kind="identity",
                title=f"{now.label} has a different {what}",
                detail=f"{before} -> {after}: the box was replaced, or this is a different box",
                devices=(now.id,),
            )


def _fabric_changes(old: Device, now: Device) -> Iterator[Change]:
    if old.nickname and now.nickname and old.nickname != now.nickname:
        yield Change(
            kind="fabric",
            title=f"{now.label} advertises nickname {now.nickname}",
            detail=f"was {old.nickname}",
            devices=(now.id,),
        )
    if old.area != now.area and (old.area or now.area):
        yield Change(
            kind="fabric",
            title=f"{now.label} is in area {now.area or 'none'}",
            detail=f"was {old.area or 'none'}",
            devices=(now.id,),
        )
    if old.vist_peer != now.vist_peer:
        yield Change(
            kind="fabric",
            title=f"{now.label} has {'no' if not now.vist_peer else 'a new'} vIST partner",
            detail=f"{old.vist_peer or 'none'} -> {now.vist_peer or 'none'}",
            devices=(now.id,),
        )
    gained = sorted(set(now.isids) - set(old.isids))
    lost = sorted(set(old.isids) - set(now.isids))
    if gained or lost:
        yield Change(
            kind="fabric",
            title=f"{now.label} carries {len(now.isids)} I-SIDs, was {len(old.isids)}",
            detail=_added_removed(gained, lost),
            devices=(now.id,),
        )
    yield from _service_changes(old, now)


def _service_changes(old: Device, now: Device) -> Iterator[Change]:
    """A service that was rebound, or that gained or lost its attachments (0025).

    An I-SID count that did not move hides both of these, and both are the kind
    of change somebody made on purpose on a Tuesday and nobody wrote down: a
    VLAN pointed at a different I-SID, or the ports taken out of a service that
    is still configured.
    """
    before = {service.isid: service for service in old.services}
    after = {service.isid: service for service in now.services}
    for isid in sorted(set(before) & set(after)):
        was, is_now = before[isid], after[isid]
        if was.vlan_id != is_now.vlan_id:
            yield Change(
                kind="fabric",
                title=f"{now.label} binds I-SID {isid} to VLAN {is_now.vlan_id or 'none'}",
                detail=f"was VLAN {was.vlan_id or 'none'}",
                devices=(now.id,),
            )
        gained_ports = sorted(set(is_now.ports) - set(was.ports))
        lost_ports = sorted(set(was.ports) - set(is_now.ports))
        if gained_ports or lost_ports:
            yield Change(
                kind="fabric",
                title=f"{now.label} I-SID {isid} is on {len(is_now.ports)} ports, "
                f"was {len(was.ports)}",
                detail=_added_removed(gained_ports, lost_ports),
                devices=(now.id,),
            )


def _routing_changes(old: Device, now: Device) -> Iterator[Change]:
    before = {vrf.name: vrf for vrf in old.vrfs}
    after = {vrf.name: vrf for vrf in now.vrfs}
    gained = sorted(set(after) - set(before))
    lost = sorted(set(before) - set(after))
    if gained or lost:
        yield Change(
            kind="routing",
            title=f"{now.label} has {len(after)} VRFs, was {len(before)}",
            detail=_added_removed(gained, lost),
            devices=(now.id,),
        )
    for name in sorted(set(before) & set(after)):
        yield from _one_vrf_changes(now, name, before[name], after[name])


def _one_vrf_changes(now: Device, name: str, was: Vrf, is_now: Vrf) -> Iterator[Change]:
    """What changed inside one VRF between two runs.

    The count is always there. The prefixes are there only if both runs were
    asked to keep them (0027), and then they say which ones - including the
    change a count cannot show, where one prefix arrived as another left.
    """
    note = _default_route(was.has_default_route, is_now.has_default_route)
    gained: list[str] = []
    lost: list[str] = []
    if was.routes and is_now.routes:
        old_set = {route.prefix for route in was.routes}
        new_set = {route.prefix for route in is_now.routes}
        gained = sorted(new_set - old_set)
        lost = sorted(old_set - new_set)
        if gained or lost:
            yield Change(
                kind="routing",
                title=f"{now.label} VRF {name} has {is_now.prefix_count} prefixes, "
                f"was {was.prefix_count}",
                detail="; ".join(part for part in (_added_removed(gained, lost), note) if part),
                devices=(now.id,),
            )
            return

    if was.prefix_count != is_now.prefix_count:
        yield Change(
            kind="routing",
            title=f"{now.label} VRF {name} has {is_now.prefix_count} prefixes, "
            f"was {was.prefix_count}",
            detail=note,
            devices=(now.id,),
        )


# --------------------------------------------------------------------- links


def _link_changes(previous: Plan, current: Plan, renaming: dict[str, str]) -> Iterator[Change]:
    """Links, with a moved port reported as a move rather than two changes."""
    before = {_link_key(_renamed(link, renaming)): link for link in previous.links}
    after = {_link_key(link): link for link in current.links}
    gone = [before[key] for key in sorted(set(before) - set(after))]
    new = [after[key] for key in sorted(set(after) - set(before))]

    for old_link in list(gone):
        ends = _renamed(old_link, renaming).ends()
        moved = next((link for link in new if link.ends() == ends), None)
        if moved is None:
            continue
        gone.remove(old_link)
        new.remove(moved)
        yield Change(
            kind="port-moved",
            title=f"the link {_ends(current, moved)} moved",
            detail=f"{old_link.a_port or '?'}/{old_link.b_port or '?'} -> "
            f"{moved.a_port or '?'}/{moved.b_port or '?'}",
            devices=tuple(sorted(moved.ends())),
        )

    for link in gone:
        yield Change(
            kind="link-gone",
            title=f"the link {_ends(previous, link)} is gone",
            detail=f"was {link.a_port or '?'} to {link.b_port or '?'}, "
            f"by {', '.join(str(source) for source in link.sources) or 'nothing recorded'}",
            devices=tuple(sorted(link.ends())),
        )
    for link in new:
        yield Change(
            kind="link-new",
            title=f"a new link {_ends(current, link)}",
            detail=f"{link.a_port or '?'} to {link.b_port or '?'}, "
            f"by {', '.join(str(source) for source in link.sources) or 'nothing recorded'}",
            devices=tuple(sorted(link.ends())),
        )


def _link_key(link: Link) -> tuple[str, str, str, str]:
    return (link.a, link.b, link.a_port, link.b_port)


def _renamed(link: Link, renaming: dict[str, str]) -> Link:
    """The same link, with the previous run's device ids read as this run's."""
    if not renaming or not (renaming.keys() & link.ends()):
        return link
    a, b = renaming.get(link.a, link.a), renaming.get(link.b, link.b)
    a_port, b_port = link.a_port, link.b_port
    if b < a:  # keep `model.Link`'s orientation rule after the renaming
        a, b, a_port, b_port = b, a, b_port, a_port
    return replace(link, a=a, b=b, a_port=a_port, b_port=b_port)


def _ends(plan: Plan, link: Link) -> str:
    return f"{_label(plan, link.a)} - {_label(plan, link.b)}"


def _label(plan: Plan, device_id: str) -> str:
    device = plan.device(device_id)
    return device.label if device else device_id


def _added_removed(gained: list[int] | list[str], lost: list[int] | list[str]) -> str:
    parts = []
    if gained:
        parts.append(f"new: {', '.join(str(item) for item in gained[:8])}")
    if lost:
        parts.append(f"gone: {', '.join(str(item) for item in lost[:8])}")
    return "; ".join(parts)


def _default_route(before: bool, after: bool) -> str:
    if before == after:
        return ""
    return "it now has a default route" if after else "it has lost its default route"
