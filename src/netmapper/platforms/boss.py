"""Reading one ERS / BOSS stackable - the second platform (0011, 0031).

These are the access switches the fabric has not reached yet: ERS 4000/5000
series, BOSS, ex-Avaya, ex-Nortel. On the plan they are ordinary nodes with
ordinary ports and ordinary neighbours, and **most of what a Fabric Engine node
carries is simply absent on them** - no SPB system id, no nickname, no area, no
I-SIDs, no VRFs. Every one of those is left empty here rather than filled in
with something plausible, which is the whole point: a plan that shows an ERS
with a blank nickname column is telling the truth about an ERS.

Five commands, and each one is in `fabric_weft`'s ERS fixtures because real work
captures of production switches exist for exactly these five (fabric-weft 0032):

    show sys-info       who it is, what it runs, how long it has been up
    show interfaces     every front port, its state and its speed
    show mlt            the link bundles
    show lldp neighbor  what it is cabled to
    show ist            its SMLT partner, if it has one

What is NOT run, and the reasons are not laziness:

* **`show running-config`** would give the operator's port names, which no other
  command on BOSS prints, and it also prints RADIUS keys and SNMP community
  strings in the clear. netmapper writes artifacts people mail around (0019), so
  port descriptions stay empty.
* **`show mac-address-table`** is the volatile table 0022 keeps out of the
  snapshot, and `netmapper find` reads it live instead.
* **`show vlan`** has nothing to attach to: the plan's service layer is I-SIDs
  (0025), and a platform VLAN on an access switch is not one.
* **`show smlt` / `show slt` / `show lacp`** have no capture behind them at all
  (0010). So a bundle here never claims to be split across a pair, and the SMLT
  column on an ERS bundle is `false` because it is unknown, not because it is no.
  `show ist` still names the partner, which is the half that puts both switches
  on the plan as a pair.

As with Fabric Engine, this module resolves nothing: it reports what the switch
said and `collect` turns claims into links once every device has been read.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any, TypeVar

import fabric_weft as weft

from ..commands import Catalogue, Defaults
from ..model import Bundle, Device, Port, Role, Source, Status, normalize_mac
from .base import Claim, Collected, Runner, collect_steps

KEY = "boss"
VENDOR = "Extreme Networks"
"""Who supports the box today. The badge on the front may say Avaya or Nortel -
the ERS line went Nortel -> Avaya -> Extreme - and `show sys-info` names none of
the three, so this is the one field here that is knowledge rather than output."""

# `show sys-info` and an LLDP system description both say this about an ERS:
# 'Ethernet Routing Switch 5952GTS HW:02 FW:6.6.5.6 SW:v7.6.9.012'. Deliberately
# the long phrase: 'ERS' matches the middle of 'VERSION' and bare 'Ethernet
# Switch' is what a Juniper EX calls itself in its own LLDP description.
BANNER_WORDS = ("ethernet routing switch",)

# The five commands, as netmapper ships them. The labels are the contract - each
# feeds a particular fabric-weft parser - and the text is a default that
# `commands.toml` may override per release (0035), which matters more here than
# anywhere else: this family spans a decade of firmware and the ERS in the next
# cabinet may not take the same words.
DEFAULTS = Defaults(
    probe="show sys-info",
    groups={
        "identity": (("sys_info", "show sys-info"),),
        "ports": (
            ("interfaces", "show interfaces"),
            ("mlt", "show mlt"),
        ),
        "neighbours": (("lldp", "show lldp neighbor"),),
        "pair": (("ist", "show ist"),),
    },
)
AFTER_IDENTITY = ("ports", "neighbours", "pair")

DIGITS = re.compile(r"(\d+)")

RecordT = TypeVar("RecordT")
Parse = Callable[..., "weft.ParseResult[RecordT]"]


def port_key(name: str) -> tuple[object, ...]:
    """Sort '7' before '10', and '1/7' before '2/1'."""
    return tuple(int(part) if part.isdigit() else part for part in DIGITS.split(name))


class Boss:
    """ERS / BOSS, read over SSH. Holds no state; one instance reads every device."""

    key = KEY
    netmiko_device_type = "extreme_ers"
    defaults = DEFAULTS

    def __init__(self, commands: Catalogue | None = None) -> None:
        self.commands = commands or Catalogue()
        # The same command Fabric Engine probes with: an ERS answers it too, and
        # names itself an "Ethernet Routing Switch" in the reply.
        self.probe = self.commands.probe(KEY, DEFAULTS)

    def _steps(self, *groups: str, release: str = "") -> tuple[tuple[str, str], ...]:
        return self.commands.steps(KEY, DEFAULTS, *groups, release=release)

    def identifies(self, banner: str) -> bool:
        lowered = banner.lower()
        return any(word in lowered for word in BANNER_WORDS)

    def collect(
        self, runner: Runner, device: Device, *, deep: bool, keep_routes: bool = False
    ) -> Collected:
        """Read one ERS. `deep` and `keep_routes` change nothing here.

        `deep` asks for the fabric-wide tables, and an ERS is in no fabric;
        `keep_routes` asks for every prefix, and no route is read. Both are
        accepted and ignored, so the caller needs no special case (`base`).
        """
        device.platform = KEY
        device.vendor = VENDOR
        device.status = Status.READ
        device.role = Role.ACCESS  # outside the fabric; nothing here says otherwise

        # Identity on its own, first: the release it answers with is what picks
        # the commands for everything after it (0035).
        output = collect_steps(runner, device, self._steps("identity"))
        self._identity(device, output)
        output |= collect_steps(
            runner, device, self._steps(*AFTER_IDENTITY, release=device.release)
        )

        device.ports = self._ports(device, output)
        device.bundles = self._bundles(device, output)

        return Collected(device=device, claims=self._claims(device, output))

    # ------------------------------------------------------------------ identity

    def _identity(self, device: Device, output: dict[str, str]) -> None:
        """Name, model and release from `show sys-info`, and nothing invented.

        An ERS has no SPB system id, nickname or area, so `device.id` stays the
        address or name it was dialled by - which is also why an ERS that moves
        to a new management address looks like a new node, and a fabric member
        does not (`model.Device`).
        """
        for info in _records(device, output, "sys_info", weft.parse_ers_sys_info):
            device.name = device.name or info.sys_name
            device.description = info.description
            device.model = info.model
            device.release = info.release or ""
            device.uptime = _uptime(info.uptime)

    # --------------------------------------------------------------------- ports

    def _ports(self, device: Device, output: dict[str, str]) -> list[Port]:
        """One `Port` per row of `show interfaces`.

        `description` and `media` stay empty: the operator's port name is only in
        `show running-config`, which is not read, and BOSS prints no media type
        for a port at all (switch-migrator wanted `show interfaces gbic-info`
        for exactly that and has no real capture of it either).
        """
        ports: dict[str, Port] = {}
        for interface in _records(device, output, "interfaces", weft.parse_ers_interfaces):
            ports[interface.port] = Port(
                name=interface.port,
                admin_up=interface.admin_up,
                oper_up=interface.oper_up,
                speed_mbps=interface.speed_mbps,
                mlt_id=interface.trunk_id,
            )
        # A member of a bundle whose port row was not read still belongs to it.
        for mlt in _records(device, output, "mlt", weft.parse_ers_mlts):
            for member in mlt.members:
                ports.setdefault(member, Port(name=member)).mlt_id = mlt.mlt_id
        return [ports[name] for name in sorted(ports, key=port_key)]

    def _bundles(self, device: Device, output: dict[str, str]) -> list[Bundle]:
        """Every MLT the switch has, including a disabled one and one with no legs.

        An MLT configured with no members is worth drawing: it is either a
        leftover or a link that never came up, and both are things somebody
        looking at the plan wants to see. `smlt` is false throughout - see the
        module docstring - and `lacp_up` is None because `show lacp` is not read.
        """
        return [
            Bundle(
                mlt_id=mlt.mlt_id,
                name=mlt.name or "",
                members=mlt.members,
                smlt=False,
                lacp_up=None,
            )
            for mlt in sorted(
                _records(device, output, "mlt", weft.parse_ers_mlts), key=lambda m: m.mlt_id
            )
        ]

    # -------------------------------------------------------------------- claims

    def _claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        claims = [*self._lldp_claims(device, output), *self._ist_claims(device, output)]
        return [claim for claim in claims if claim.identifies_anything()]

    def _lldp_claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        """What the neighbour said about itself - the only link source an ERS has.

        There is no adjacency database on this side and no LACP partner read, so
        if LLDP is off on a port, netmapper does not know what is on it. That is
        a real gap in the plan and it is drawn as one (0013).
        """
        return [
            Claim(
                source=Source.LLDP,
                local_port=neighbour.local_port,
                remote_name=neighbour.system_name or "",
                remote_address=neighbour.address or "",
                remote_mac=normalize_mac(neighbour.chassis_id),
                remote_port=neighbour.port_id or "",
                remote_description=neighbour.system_description or "",
                remote_capabilities=neighbour.system_capabilities or "",
                speed_mbps=_speed_of(device, neighbour.local_port),
                bundle_id=_bundle_of(device, neighbour.local_port),
            )
            for neighbour in _records(device, output, "lldp", weft.parse_ers_lldp_neighbors)
        ]

    def _ist_claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        """The SMLT partner, by the address of its IST VLAN.

        Reported under `Source.VIST` and tagged `vist` although an ERS IST is not
        virtual: the tag is what makes `collect` set both switches as each
        other's partner, and that relationship is the same one. What differs is
        the transport - an ERS runs its IST over a cable, a Fabric Engine pair
        runs it over the fabric - and the plan's fabric layer says which.
        """
        return [
            Claim(source=Source.VIST, remote_address=ist.peer_ip or "", tags=("vist",))
            for ist in _records(device, output, "ist", weft.parse_ers_ist)
            if ist.peer_ip and ist.enabled is not False
        ]


# ----------------------------------------------------------------------- helpers


def _records(
    device: Device, output: dict[str, str], label: str, parse: Parse[RecordT]
) -> tuple[RecordT, ...]:
    """Parse one step's output, noting on the device anything unreadable in it."""
    text = output.get(label)
    if text is None:  # the command itself failed; collect_steps already said so
        return ()
    result = parse(text)
    _note_skipped(device, result)
    return result.records


def _note_skipped(device: Device, result: weft.ParseResult[Any]) -> None:
    """Record lines the parser could not read - but not an absent table.

    A switch with no IST prints nothing for it, and a parser that found no table
    reports a skipped line with no text. On an access switch that is the honest
    answer and not a problem, so it does not go on the plan (the same rule, and
    the same reasoning, as `fabric_engine._note_skipped`).
    """
    for skipped in result.skipped:
        if skipped.line.strip():
            device.problems.append(f"{result.command}: {skipped.reason}: {skipped.line.strip()}")


def _speed_of(device: Device, port: str | None) -> int | None:
    found = device.port(port) if port else None
    return found.speed_mbps if found else None


def _bundle_of(device: Device, port: str | None) -> int | None:
    """The MLT a port is in, so an LLDP link carries its bundle like an MLT claim."""
    found = device.port(port) if port else None
    return found.mlt_id if found else None


def _uptime(uptime: Any) -> str:
    """A timedelta to the short word the inventory layer prints."""
    seconds = int(getattr(uptime, "total_seconds", lambda: 0)())
    if seconds <= 0:
        return ""
    days, rest = divmod(seconds, 86400)
    hours, minutes = divmod(rest // 60, 60)
    return f"{days}d {hours:02d}h{minutes:02d}" if days else f"{hours:02d}h{minutes:02d}"


PLATFORM = Boss()
