"""Reading one Juniper Junos box - the third platform, and the least proven one.

**Nothing in this module has ever met a Junos device.** The parsers it calls
were written against sample output from Juniper's own CLI reference
(fabric-weft's `junos-doc-derived*` fixtures and its decision 0032), the session
profile it opens with is doc-derived too (fabric-weft 0031,
`PlatformProfile.verified=False`, which makes every live session say so in its
`setup_warnings`), and netmapper's own decision 0031 says what that means for a
plan. Read this module as a first draft that parses the vendor's documentation
correctly; whether it parses this estate's SRXes correctly is unknown until
somebody runs it.

That is why it is small. Three commands:

    show version           host name, model, release
    show interfaces terse  every interface, its state, its addresses, its bundle
    show lldp neighbors    what it is cabled to

`show route` is not run. A plain `show route` on an SRX with a BGP feed prints
tens of thousands of prefixes, the documented samples for it are nearly all
MPLS and `extensive` variants, and a routing-table parser built on that would be
the least trustworthy thing in the tool sitting on the largest output. So
`device.vrfs` is empty and the plan's routing layer has nothing from a Junos
node - the links to it still come from both ends' LLDP, and a fabric node's own
next hop into it is still a route hint from the side that was read properly.

Also empty, and deliberately:

* **`bundles`** - a `Bundle` on the plan is an MLT *number*, and a Junos
  aggregate is a *name*: `reth0` and `fab0` would both be bundle 0 on one
  device. Rather than invent ids, this leaves the list empty. The membership is
  not lost - `aenet --> reth0.0` on a member port and the Parent Interface
  column of `show lldp neighbors` both say it, and a named bundle on the plan
  needs a model change and a decision of its own.
* **`system_id`, `nickname`, `area`, `isids`, `services`, `vist_peer`** - SPB
  concepts, and this is not an SPB node.
* **`serial`, `base_mac`, port `media` and port `description`** - none of the
  three commands prints them. `show chassis hardware` would give the first two
  and is not run, because one more command for an inventory field is not worth
  it on the platform we are least sure of.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Callable
from typing import Any, TypeVar

import fabric_weft as weft

from ..commands import Catalogue, Defaults
from ..model import Device, Port, Role, Source, Status, normalize_mac
from .base import Claim, Collected, Runner, collect_steps

KEY = "junos"
VENDOR = "Juniper Networks"

# What a Junos box says about itself: `show version` prints 'Junos: 24.2I-...',
# and its LLDP system description begins 'Juniper Networks, Inc. ex4300-24p ...'.
# Both are how this platform gets recognised at all, because netmapper's probe is
# `show sys-info`, which Junos does not have (see decision 0031).
BANNER_WORDS = ("junos", "juniper")

# What this platform sends, as netmapper ships it - and the one platform where
# the defaults are read off vendor documentation rather than a capture (0031),
# so being able to correct a command in `commands.toml` without a release of
# this tool is the point rather than a convenience (0035).
DEFAULTS = Defaults(
    probe="show version",
    groups={
        "identity": (("version", "show version"),),
        "ports": (("interfaces", "show interfaces terse"),),
        "neighbours": (("lldp", "show lldp neighbors"),),
    },
)
AFTER_IDENTITY = ("ports", "neighbours")

# A front port as Junos names one: '<media>-<fpc>/<pic>/<port>', with an optional
# channel ('t1-0/1/0:0'). Everything else in `show interfaces terse` is either a
# logical unit ('ge-0/0/1.0'), an aggregate ('ae31', 'reth0', 'fab0') or a
# pseudo-interface ('dsc', 'gre', 'lo0', 'irb', 'tap', 'vtep') - and none of
# those is a cable somebody can trace.
PHYSICAL_PORT = re.compile(r"[a-z]+-\d+/\d+/\d+(?::\d+)?")
# The out-of-band management ports, which ARE sockets on the chassis.
MANAGEMENT_PORT = re.compile(r"(?:fxp|em)\d+")
# Junos reserves these units of lo0 for its own use; their addresses are internal
# and are not this box as anything else on the network could reach it.
INTERNAL_LOOPBACK_UNIT = 16384
ADDRESS_FAMILIES = frozenset({"inet", "inet6"})
# 'ge-0/0/1.0' -> the physical port the plan draws, '.0' and all.
UNIT = re.compile(r"\.\d+$")

# What `show version`'s model field says, and what that makes the box. Only the
# three families there is evidence for: an SRX and an MX in the sample output of
# the version page, an EX in the LLDP page's system description. Anything else
# stays UNKNOWN rather than being guessed from a product-line letter.
ROLES: tuple[tuple[str, Role], ...] = (
    ("srx", Role.ROUTER),
    ("mx", Role.ROUTER),
    ("ex", Role.ACCESS),
)

RecordT = TypeVar("RecordT")
Parse = Callable[..., "weft.ParseResult[RecordT]"]

PORT_PARTS = re.compile(r"(\d+)")


def port_key(name: str) -> tuple[object, ...]:
    """Sort 'ge-0/0/2' before 'ge-0/0/10', and 'ge-0/0/0' before 'ge-7/0/0'."""
    return tuple(int(part) if part.isdigit() else part for part in PORT_PARTS.split(name))


class Junos:
    """Juniper Junos, read over SSH. Doc-derived; see the module docstring."""

    key = KEY
    netmiko_device_type = "juniper_junos"
    defaults = DEFAULTS

    def __init__(self, commands: Catalogue | None = None) -> None:
        self.commands = commands or Catalogue()
        # `show sys-info` is not a Junos command at all, so this family needs a
        # probe of its own (0032).
        self.probe = self.commands.probe(KEY, DEFAULTS)

    def _steps(self, *groups: str, release: str = "") -> tuple[tuple[str, str], ...]:
        return self.commands.steps(KEY, DEFAULTS, *groups, release=release)

    def identifies(self, banner: str) -> bool:
        lowered = banner.lower()
        return any(word in lowered for word in BANNER_WORDS)

    def collect(
        self, runner: Runner, device: Device, *, deep: bool, keep_routes: bool = False
    ) -> Collected:
        """Read one Junos box. `deep` and `keep_routes` change nothing here.

        `deep` asks for the fabric-wide tables and this is not a fabric member;
        `keep_routes` asks for every prefix and no route is read.
        """
        # Identity on its own, first: the release it answers with is what picks
        # the commands for everything after it (0035).
        output = collect_steps(runner, device, self._steps("identity"))
        self._identity(device, output)
        output |= collect_steps(
            runner, device, self._steps(*AFTER_IDENTITY, release=device.release)
        )

        device.platform = KEY
        device.vendor = VENDOR
        device.status = Status.READ

        interfaces = _records(device, output, "interfaces", weft.parse_junos_interfaces_terse)
        device.ports = _ports(interfaces)
        _addresses(device, interfaces)

        return Collected(device=device, claims=self._claims(device, output))

    # ------------------------------------------------------------------ identity

    def _identity(self, device: Device, output: dict[str, str]) -> None:
        for version in _records(device, output, "version", weft.parse_junos_version):
            device.name = device.name or version.host_name
            device.model = version.model
            device.release = version.release or ""
            device.role = _role(version.model)
        # `show version` prints no sysDescr-like line, so whatever a neighbour's
        # LLDP said about this box stays as its description rather than being
        # replaced by something assembled here.

    # -------------------------------------------------------------------- claims

    def _claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        claims = self._lldp_claims(device, output)
        return [claim for claim in claims if claim.identifies_anything()]

    def _lldp_claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        """What the neighbour said - the only link source this platform reads.

        `local_port` loses its logical unit: Junos reports a neighbour on
        `xe-3/0/4.0` and the plan's physical layer has the port `xe-3/0/4`, so
        without that the link would hang off a port the device does not list.

        `port_info` is the far end's port *or its description* - Juniper
        documents it as either and the summary view does not say which - so it
        goes in as `remote_port` and means "what the far end calls it".
        """
        return [
            Claim(
                source=Source.LLDP,
                local_port=_physical(neighbour.local_interface),
                remote_name=neighbour.system_name or "",
                remote_mac=normalize_mac(neighbour.chassis_id),
                remote_port=neighbour.port_info or "",
                speed_mbps=None,  # `show interfaces terse` prints no speed
            )
            for neighbour in _records(device, output, "lldp", weft.parse_junos_lldp_neighbors)
        ]


# ----------------------------------------------------------------------- helpers


def _ports(interfaces: tuple[weft.JunosInterface, ...]) -> list[Port]:
    """The front ports among the interfaces, in slot order.

    `show interfaces terse` lists everything the kernel has - tunnels, the
    discard interface, loopbacks, aggregates, one row per logical unit - and a
    physical layer full of `gre` and `lo0.16385` is a physical layer nobody
    reads. Only the two forms that are sockets on the chassis become ports.
    """
    ports = {
        interface.interface: Port(
            name=interface.interface,
            admin_up=interface.admin_up,
            oper_up=interface.link_up,
        )
        for interface in interfaces
        if PHYSICAL_PORT.fullmatch(interface.interface)
        or MANAGEMENT_PORT.fullmatch(interface.interface)
    }
    return [ports[name] for name in sorted(ports, key=port_key)]


def _addresses(device: Device, interfaces: tuple[weft.JunosInterface, ...]) -> None:
    """Every IP address that is this box, so another node's next hop can resolve it.

    Three kinds of address are left out on purpose, and each one would be a wrong
    link rather than a missing one:

    * **loopback and unspecified addresses** - every Junos box has 127.0.0.1, so
      a next hop of 127.0.0.1 anywhere would resolve to whichever one was read
      first;
    * **`lo0.16384` and `lo0.16385`** - units Junos reserves for itself, holding
      addresses (`128.0.0.1`, `10.0.0.1`, `10.0.0.16`) that are internal to the
      box and, in the case of the 10/8 ones, perfectly plausible addresses of
      something else in a real network;
    * **anything that is not `inet` or `inet6`** - the `iso` NET address and the
      `tnp` internal id are not addresses anything routes to.

    What is left still includes the chassis-cluster fabric (`fab0`) and the
    internal control links of a cluster, because those are real addresses this
    box answers on and no rule here can tell them from a production interface.
    """
    found: dict[str, None] = {}
    for interface in interfaces:
        if _is_internal(interface.interface):
            continue
        if not ADDRESS_FAMILIES & set(interface.protocols):
            continue
        for printed in interface.addresses:
            address = _address_of(printed)
            if address:
                found.setdefault(address, None)
    device.other_addresses = tuple(
        address for address in sorted(found) if address != device.mgmt_address
    )


def _is_internal(name: str) -> bool:
    """`lo0.16385` and its sibling: Junos's own units, not addresses of the box."""
    interface, _, unit = name.partition(".")
    return interface.startswith("lo") and unit.isdigit() and int(unit) >= INTERNAL_LOOPBACK_UNIT


def _address_of(printed: str) -> str:
    """'111.1.1.1/8' -> '111.1.1.1'; a loopback or a non-address -> ''.

    `show interfaces terse` prints an address with its prefix length, without
    one on an unnumbered interface, and a `47.0005...` NET address in the same
    column for family `iso` - so this validates rather than splitting on '/'.
    """
    try:
        address = ipaddress.ip_address(printed.partition("/")[0])
    except ValueError:
        return ""
    return "" if address.is_loopback or address.is_unspecified else str(address)


def _physical(interface: str) -> str:
    """'xe-3/0/4.0' -> 'xe-3/0/4'. A name with no unit is returned unchanged."""
    return UNIT.sub("", interface)


def _role(model: str) -> Role:
    """What the box says it is. Unrecognised models stay UNKNOWN, not 'probably'."""
    lowered = model.strip().lower()
    return next((role for prefix, role in ROLES if lowered.startswith(prefix)), Role.UNKNOWN)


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

    On a platform this unproven the skipped lines are the most valuable output
    netmapper produces: they are what the first real session will be read for.
    An absent table is still not a problem, for the reason
    `fabric_engine._note_skipped` gives.
    """
    for skipped in result.skipped:
        if skipped.line.strip():
            device.problems.append(f"{result.command}: {skipped.reason}: {skipped.line.strip()}")


PLATFORM = Junos()
