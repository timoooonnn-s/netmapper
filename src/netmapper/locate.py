"""`netmapper find`: which switch and port an end device is on (0008).

This is the one part of netmapper that reads the volatile tables, and it reads
them **live**, every time. A MAC table from this morning is worse than no MAC
table, so none of this is in the snapshot (0022); the snapshot is used only for
what it is good at - knowing which devices exist, what they are called, and
which of them is worth asking first.

In an SPB fabric this beats a plain MAC hunt, because the fabric says where to
look next. An FDB entry carries a `TUNNEL` column naming the remote BEB a MAC
was learned behind: an entry with no tunnel is on *this* switch, and an entry
with one is a pointer to the node to ask next. So `find` walks the fabric
instead of sweeping it - typically two or three sessions, not a hundred and
fifty.

The answer says the port, the switch, the VLAN or I-SID, and the devices it had
to ask to get there, with what each one said. A find that ends in nothing says
where it looked, because "not found" is only useful when you know that.
"""

from __future__ import annotations

import ipaddress
import socket
import time
from dataclasses import dataclass, field

import fabric_weft as weft

from .collect import DialFailed, Dialler
from .commands import Catalogue
from .model import Device, Plan, Sighting, Status, normalize_mac, short_name
from .platforms.base import collect_steps
from .platforms.fabric_engine import DEFAULTS as FABRIC_ENGINE_COMMANDS
from .platforms.fabric_engine import KEY as FABRIC_ENGINE

# What is asked, and in which order. ARP only when there is an address to turn
# into a MAC; the two FDBs always, because a MAC can be in a VLAN or in an
# L2 VSN and which one it is is exactly what nobody knows up front. The text of
# each is in the Fabric Engine catalogue, so `commands.toml` can correct it
# without touching this (0035).
ARP, VLAN_FDB, ISID_FDB = "arp", "vlan_fdb", "isid_fdb"

SELF = "self"  # the switch's own address, not something attached to it


@dataclass
class Answer:
    """What `find` learned, including what it tried and failed to learn."""

    reference: str
    mac: str = ""
    ip_address: str = ""
    sightings: list[Sighting] = field(default_factory=list)
    asked: list[str] = field(default_factory=list)  # device labels, in order
    notes: list[str] = field(default_factory=list)  # what each step said

    @property
    def found(self) -> bool:
        return bool(self.sightings)

    @property
    def best(self) -> Sighting | None:
        """A sighting on a local port beats one that only pointed somewhere."""
        local = [sighting for sighting in self.sightings if sighting.learned_locally]
        found = local or self.sightings
        return found[0] if found else None


@dataclass
class _Hit:
    """One device's answer about the MAC: where it is, or who to ask next."""

    sighting: Sighting | None = None
    next_device: Device | None = None
    note: str = ""


@dataclass
class Locator:
    """`find`, against one stored plan and a live session to a device or three."""

    plan: Plan
    dialler: Dialler
    max_sessions: int = 10  # a find is not a sweep (0021)
    pace: float = 0.0
    resolve_names: bool = True  # turn a host name into an address with the system resolver
    commands: Catalogue = field(default_factory=Catalogue)

    def find(self, reference: str, *, start: str = "") -> Answer:
        answer = Answer(reference=reference.strip())
        self._interpret(answer)
        if not (answer.mac or answer.ip_address):
            answer.notes.append(
                f"{reference!r} is not a MAC or an address, and no name resolved to one"
            )
            return answer

        queue = self._order(answer, start)
        if not queue:
            answer.notes.append("no device in this plan was read, so there is nobody to ask")
        while queue:
            device = queue.pop(0)
            if device.label in answer.asked:
                continue
            if len(answer.asked) >= self.max_sessions:
                answer.notes.append(f"stopped after {self.max_sessions} sessions")
                break
            hit = self._ask(device, answer)
            if hit.note:
                answer.notes.append(f"{device.label}: {hit.note}")
            if hit.next_device is not None and hit.next_device.label not in answer.asked:
                queue.insert(0, hit.next_device)  # the fabric said where to look
            if hit.sighting is not None:
                hit.sighting.hops = tuple(answer.asked)
                answer.sightings.append(hit.sighting)
                if hit.sighting.learned_locally:
                    break
        return answer

    # ----------------------------------------------------------- the reference

    def _interpret(self, answer: Answer) -> None:
        """A MAC, an address, or a name the resolver turns into an address."""
        reference = answer.reference
        mac = normalize_mac(reference)
        if mac:
            answer.mac = mac
            return
        if _is_address(reference):
            answer.ip_address = reference
            return
        if not self.resolve_names:
            answer.notes.append(f"{reference} is a name, and --no-dns means it stays one")
            return
        # DNS, because a host name is what people actually have - a ticket says
        # "pc-4711 cannot print", not a MAC. It is the same resolver that turns
        # a switch name into a session, and it is the only lookup netmapper
        # makes outside the devices themselves (0007, 0029).
        try:
            address = socket.getaddrinfo(reference, None, socket.AF_INET)[0][4][0]
        except (OSError, IndexError):
            answer.notes.append(f"DNS has no IPv4 address for {reference}")
            return
        answer.ip_address = str(address)
        answer.notes.append(f"{reference} resolved to {answer.ip_address} (DNS)")

    # --------------------------------------------------------- who to ask first

    def _order(self, answer: Answer, start: str) -> list[Device]:
        """Routers first when there is an address to resolve, edges first for a MAC.

        An address becomes a MAC in an ARP table, which only a node doing L3 has.
        A MAC is learned on an access port, which is a BEB. Either way every read
        device is a possible answer, so the order is a preference, not a filter.
        """
        read = [device for device in self.plan.devices.values() if device.status is Status.READ]
        named = self.plan.find_device(start) if start else None
        if answer.ip_address and not answer.mac:
            read.sort(key=lambda device: (not device.vrfs, device.label))
        else:
            read.sort(key=lambda device: (not device.isids, device.label))
        if named is not None and named in read:
            read.remove(named)
            read.insert(0, named)
        return read

    # ----------------------------------------------------------------- one device

    def _ask(self, device: Device, answer: Answer) -> _Hit:
        """One session: ARP if it is still needed, then both FDBs."""
        host = _host_of(device)
        if not host:
            return _Hit(note="no address or name to dial")
        if device.platform and device.platform != FABRIC_ENGINE:
            # These are Fabric Engine commands - `show i-sid mac-address-entry`
            # is not a thing anywhere else - and the fabric will happily point a
            # find at a box of another family. Say so rather than opening a
            # session to send it commands it does not have (0038).
            return _Hit(
                note=f"{device.label} is {device.platform}, and find only knows how to "
                "ask Fabric Engine"
            )
        if self.pace:
            time.sleep(self.pace)
        try:
            runner = self.dialler.open(host)
        except DialFailed as exc:
            return _Hit(note=str(exc))
        except Exception as exc:  # the transport may raise anything at all
            return _Hit(note=f"{host}: {exc}")

        answer.asked.append(device.label)
        # A scratch device to collect the commands' trouble on: `find` reads a
        # stored plan and must not write to it - a command this box does not
        # have is a note on the answer, not a problem on the plan.
        scratch = Device(id=device.id)
        try:
            wanted = ([] if answer.mac else [ARP]) + [VLAN_FDB, ISID_FDB]
            output = collect_steps(runner, scratch, self._commands(wanted))
            answer.notes.extend(f"{device.label}: {problem}" for problem in scratch.problems)
            if not answer.mac:
                self._mac_from_arp(output.get("arp", ""), answer)
            if not answer.mac:
                return _Hit(note=f"{answer.ip_address} is not in its ARP table")
            return self._from_fdb(device, answer, output)
        finally:
            runner.close()

    def _commands(self, labels: list[str]) -> list[tuple[str, str]]:
        """`(label, command)` for the volatile tables, as configured (0035).

        Fabric Engine's catalogue, because these are Fabric Engine commands:
        `show i-sid mac-address-entry` is not a thing on anything else. A device
        of another family is not asked at all (`_ask`) - the gap is real and it
        is now a sentence on the answer instead of three failed commands.
        """
        return [
            (label, self.commands.command(FABRIC_ENGINE, FABRIC_ENGINE_COMMANDS, label))
            for label in labels
        ]

    def _mac_from_arp(self, text: str, answer: Answer) -> None:
        for entry in weft.parse_arp_entries(text).records:
            if entry.ip_address == answer.ip_address:
                answer.mac = normalize_mac(entry.mac)
                answer.notes.append(f"{answer.ip_address} is {answer.mac} in VLAN {entry.vlan_id}")
                return

    def _from_fdb(self, device: Device, answer: Answer, output: dict[str, str]) -> _Hit:
        """The VLAN FDB first, then the L2 VSN one. Both can name a remote node."""
        for entry in weft.parse_mac_entries(output.get("vlan_fdb", "")).records:
            if normalize_mac(entry.mac) != answer.mac:
                continue
            if entry.status == SELF:
                return _Hit(
                    sighting=self._sighting(
                        device, answer, port=entry.port or "", vlan=entry.vlan_id
                    ),
                    note=f"that is this switch's own address, in VLAN {entry.vlan_id}",
                )
            remote = self._remote(device, entry.tunnel, entry.smlt_remote)
            if remote is not None:
                return _Hit(
                    next_device=remote,
                    sighting=self._sighting(
                        device,
                        answer,
                        port=entry.port or "",
                        vlan=entry.vlan_id,
                        tunnel=entry.tunnel or remote.label,
                        local=False,
                    ),
                    note=f"learned behind {remote.label}, in VLAN {entry.vlan_id}",
                )
            return _Hit(
                sighting=self._sighting(device, answer, port=entry.port or "", vlan=entry.vlan_id),
                note=f"learned on {entry.port or entry.interface}, VLAN {entry.vlan_id}",
            )

        for isid_entry in weft.parse_isid_mac_entries(output.get("isid_fdb", "")).records:
            if normalize_mac(isid_entry.mac) != answer.mac:
                continue
            remote = self._remote(device, isid_entry.dest_sysname, smlt=False)
            if remote is not None:
                return _Hit(
                    next_device=remote,
                    sighting=self._sighting(
                        device,
                        answer,
                        port=isid_entry.port or "",
                        isid=isid_entry.isid,
                        tunnel=remote.label,
                        local=False,
                    ),
                    note=f"in I-SID {isid_entry.isid}, behind {remote.label}",
                )
            return _Hit(
                sighting=self._sighting(
                    device, answer, port=isid_entry.port or "", isid=isid_entry.isid
                ),
                note=f"in I-SID {isid_entry.isid} on {isid_entry.port or isid_entry.interface}",
            )

        return _Hit(note=f"{answer.mac} is in neither FDB")

    def _remote(self, device: Device, tunnel: str | None, smlt: bool) -> Device | None:
        """The node an entry points at: the tunnel it names, or the vIST peer."""
        name = (tunnel or "").strip()
        if name and name.upper() not in ("-", "N/A", "LOCAL"):
            found = self.plan.find_device(name) or self.plan.find_device(short_name(name))
            if found is not None and found.id != device.id:
                return found
        if smlt and device.vist_peer:
            return self.plan.device(device.vist_peer)
        return None

    def _sighting(
        self,
        device: Device,
        answer: Answer,
        *,
        port: str,
        vlan: int | None = None,
        isid: int | None = None,
        tunnel: str = "",
        local: bool = True,
    ) -> Sighting:
        return Sighting(
            mac=answer.mac,
            device_id=device.id,
            device_label=device.label,
            port=port,
            vlan_id=vlan,
            isid=isid,
            ip_address=answer.ip_address,
            learned_locally=local,
            via_tunnel=tunnel,
        )


def locate(plan: Plan, dialler: Dialler, reference: str, **options: object) -> Answer:
    """One-shot `find`, for the CLI."""
    start = str(options.pop("start", ""))
    return Locator(plan=plan, dialler=dialler, **options).find(reference, start=start)  # type: ignore[arg-type]


def _is_address(reference: str) -> bool:
    try:
        ipaddress.ip_address(reference)
    except ValueError:
        return False
    return True


def _host_of(device: Device) -> str:
    return next((address for address in device.addresses if address), "") or short_name(device.name)
