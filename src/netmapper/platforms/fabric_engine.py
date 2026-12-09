"""Reading one Fabric Engine / VOSS switch - the flagship platform (0011).

This module is the whole of netmapper's VOSS knowledge, and it is deliberately
thin: every line of output is parsed by fabric-weft (0004), so what is left here
is the mapping from its records onto `Device`, `Claim` and `FabricMember`.

Three things shape it.

*One session, as few commands as possible.* Every command is a round trip on a
box that is also forwarding traffic, so each one has to earn its place by
feeding a layer of decision 0015 or by identifying a neighbour. `show software`
is not run: `show sys-info` already carries the release. `show ip route vrf X`
is run once per VRF the device actually has.

*It resolves nothing.* An adjacency names a system id, LLDP names a MAC and a
host name, a vIST names an address - and this module reports all of them as
claims without caring whether netmapper knows the far end. Turning claims into
links is `collect`'s job, once every device has been read (`base`).

*No volatile tables.* ARP and FDB are not read here even though the commands
exist: they are thousands of end devices that are on no layer (0007), and `find`
reads them live because a MAC table from this morning is worse than none (0022).

What `deep=True` adds is the point of the whole design: `show isis lsdb` and
`show isis spbm nick-name` on one fabric member name **every** member of the
fabric, so discovery knows where it is going before it crawls anywhere (0006).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any, TypeVar

import fabric_weft as weft

from ..commands import Catalogue, Defaults
from ..model import Bundle, Device, Port, Role, Route, Service, Source, Status, Vrf, normalize_mac
from .base import Claim, Collected, FabricMember, Runner, collect_steps

KEY = "fabric_engine"
VENDOR = "Extreme Networks"

# `show sys-info` says one of these about itself on every box in this estate.
BANNER_WORDS = ("fabricengine", "fabric engine", "voss", "vsp")

# The reader's own view of an area, not an area's name: every node calls its own
# area HOME and a multi-area neighbour's REMOTE. Useless as a group label, so
# only a real area *name* becomes `Device.area` (see `_area`).
RELATIVE_AREAS = frozenset({"home", "remote", ""})

# Routing instances that are never topology: the GRT is read by the bare command
# and the management router is the out-of-band port, which is not on the plan.
GRT = "GlobalRouter"
NOT_A_VRF = frozenset({GRT, "MgmtRouter"})

NO_NEXT_HOP = frozenset({"", "0.0.0.0", "::", "*"})
LOCAL_PROTOCOLS = frozenset({"loc", "local"})
ZERO_MAC = "00:00:00:00:00:00"

# What this platform sends, as netmapper ships it. The labels are the contract -
# each one feeds a particular fabric-weft parser - and the command text is a
# default that `commands.toml` may override per release (0035). The groups exist
# so that identity goes first: the release it answers with is what picks the
# commands for everything after it.
DEFAULTS = Defaults(
    probe="show sys-info",
    groups={
        "identity": (("sys_info", "show sys-info"),),
        "ports": (
            ("port_names", "show interfaces gigabitEthernet name"),
            ("port_interfaces", "show interfaces gigabitEthernet interface"),
            ("mlt", "show mlt"),
            ("smlt", "show smlt mlt"),
            ("lacp", "show lacp interface"),
        ),
        "neighbours": (("lldp", "show lldp neighbor"),),
        "fabric": (
            ("isis", "show isis"),
            ("spbm", "show isis spbm"),
            ("adjacencies", "show isis adjacencies"),
            ("vist", "show virtual-ist"),
            ("isids", "show i-sid"),
        ),
        "routing": (
            ("vrfs", "show ip vrf"),
            ("ip_interfaces", "show ip interface"),
            ("routes", "show ip route"),
        ),
        # Only on a device discovery wants the whole fabric from (decision 0006).
        "fabric_wide": (
            ("lsdb", "show isis lsdb"),
            ("nicknames", "show isis spbm nick-name"),
        ),
        # Not a group `collect` ever runs: one command per routing instance the
        # device turned out to have, so the platform formats it itself. `{vrf}`
        # is replaced with the instance name.
        "per_vrf": (("routes_vrf", "show ip route vrf {vrf}"),),
        # `netmapper find` reads these live, every time, and stores nothing from
        # them (0008, 0022). Also not a group `collect` runs - they are here so
        # that every command netmapper can send is in one catalogue and one
        # file (0035).
        "locate": (
            ("arp", "show ip arp"),
            ("vlan_fdb", "show vlan mac-address-entry"),
            ("isid_fdb", "show i-sid mac-address-entry"),
        ),
    },
)
AFTER_IDENTITY = ("ports", "neighbours", "fabric", "routing")

DIGITS = re.compile(r"(\d+)")

RecordT = TypeVar("RecordT")
Parse = Callable[[str], "weft.ParseResult[RecordT]"]


def port_key(name: str) -> tuple[object, ...]:
    """Sort `1/2` before `1/10`, and anything unparseable last but stably."""
    return tuple(int(part) if part.isdigit() else part for part in DIGITS.split(name))


class FabricEngine:
    """Fabric Engine / VOSS, read over SSH.

    Holds no state: one instance reads every device, so a run is one object and
    the per-device state lives on the `Device` it is filling in.
    """

    key = KEY
    netmiko_device_type = "extreme_vsp"
    defaults = DEFAULTS

    def __init__(self, commands: Catalogue | None = None) -> None:
        self.commands = commands or Catalogue()
        self.probe = self.commands.probe(KEY, DEFAULTS)

    def _steps(self, *groups: str, release: str = "") -> tuple[tuple[str, str], ...]:
        return self.commands.steps(KEY, DEFAULTS, *groups, release=release)

    def _vrf_routes(self, vrf: str, release: str) -> str:
        """The route table of one routing instance. `{vrf}` is the instance."""
        template = self.commands.command(KEY, DEFAULTS, "routes_vrf", release=release)
        return template.replace("{vrf}", vrf)

    def identifies(self, banner: str) -> bool:
        lowered = banner.lower()
        return any(word in lowered for word in BANNER_WORDS)

    def collect(
        self, runner: Runner, device: Device, *, deep: bool, keep_routes: bool = False
    ) -> Collected:
        device.platform = KEY
        device.vendor = VENDOR
        device.status = Status.READ

        # Identity on its own, first: the release it answers with is what picks
        # the commands for everything after it (0035). It is the same command
        # the probe already ran, so the session answers it from memory.
        output = collect_steps(runner, device, self._steps("identity"))
        self._sys_info(device, output)
        groups = (*AFTER_IDENTITY, *(("fabric_wide",) if deep else ()))
        output |= collect_steps(runner, device, self._steps(*groups, release=device.release))

        self._identity(device, output)
        ports = self._ports(device, output)
        bundles = self._bundles(device, output)
        isids = _records(device, output, "isids", weft.parse_isids)
        routes = self._routing(runner, device, output, keep_routes=keep_routes)

        device.ports = ports
        device.bundles = bundles
        device.services = [_service(isid) for isid in sorted(isids, key=lambda i: i.isid)]
        device.isids = tuple(sorted({isid.isid for isid in isids}))
        device.role = _role(device, isids)

        return Collected(
            device=device,
            claims=self._claims(device, output, bundles, routes),
            fabric_members=self._fabric_members(device, output) if deep else [],
        )

    # ------------------------------------------------------------------ identity

    def _sys_info(self, device: Device, output: dict[str, str]) -> None:
        """Who the box is and what it runs, from the one command that goes first.

        Read on its own, before the rest of the commands are even chosen: the
        release in here is what `commands.toml` matches a release block against
        (0035).
        """
        for info in _records(device, output, "sys_info", weft.parse_sys_info):
            device.name = device.name or info.sys_name
            device.description = info.description
            device.model = info.model or info.chassis
            device.release = info.release or ""
            device.serial = info.serial_number or ""
            device.uptime = _uptime(info.uptime)
            device.base_mac = normalize_mac(info.base_mac)

    def _identity(self, device: Device, output: dict[str, str]) -> None:
        """The rest of what the box is, from the fabric's own tables.

        `_sys_info` has already run - `collect` needs the release before it can
        pick these commands - so this is the half that comes from `show isis`
        and friends.
        """
        for settings in _records(device, output, "isis", weft.parse_isis_settings):
            device.system_id = settings.system_id
            device.name = device.name or (settings.router_name or "")
            # A CLIP is the address the fabric itself routes to this node, so it
            # is the one a neighbour's next hop or LLDP reply is likeliest to
            # name. Kept as an address of this box either way (`_addresses`).
            device.mgmt_address = device.mgmt_address or (settings.ip_source_address or "")

        for instance in _records(device, output, "spbm", weft.parse_spbm_instances):
            device.nickname = device.nickname or (instance.nickname or "")

        device.area = _area(device, output)
        _addresses(device, output)

    # --------------------------------------------------------------------- ports

    def _ports(self, device: Device, output: dict[str, str]) -> list[Port]:
        ports: dict[str, Port] = {}

        for named in _records(device, output, "port_names", weft.parse_port_names):
            ports[named.port] = Port(
                name=named.port,
                description=named.name or "",  # what the operator called it
                media=named.description,  # what the port is, e.g. 1000BaseTX
                oper_up=named.oper_up,
                speed_mbps=named.speed_mbps or None,
            )

        for interface in _records(device, output, "port_interfaces", weft.parse_port_interfaces):
            port = ports.setdefault(interface.port, Port(name=interface.port))
            port.admin_up = interface.admin_up
            port.oper_up = interface.oper_up
            port.mac = normalize_mac(interface.mac)
            port.description = port.description or interface.description

        for mlt in _records(device, output, "mlt", weft.parse_mlts):
            for member in mlt.members:
                ports.setdefault(member, Port(name=member)).mlt_id = mlt.mlt_id

        return [ports[name] for name in sorted(ports, key=port_key)]

    def _bundles(self, device: Device, output: dict[str, str]) -> list[Bundle]:
        smlt_ids = {
            record.mlt_id for record in _records(device, output, "smlt", weft.parse_smlt_mlts)
        }
        return [
            Bundle(
                mlt_id=mlt.mlt_id,
                name=mlt.name,
                members=mlt.members,
                smlt=mlt.mlt_id in smlt_ids or mlt.admin_type == "smlt",
                lacp_up=mlt.lacp_oper_up,
            )
            for mlt in sorted(
                _records(device, output, "mlt", weft.parse_mlts), key=lambda m: m.mlt_id
            )
        ]

    # ------------------------------------------------------------------- routing

    def _routing(
        self,
        runner: Runner,
        device: Device,
        output: dict[str, str],
        *,
        keep_routes: bool = False,
    ) -> dict[str, list[weft.IpRoute]]:
        """Routes per VRF, and `device.vrfs` summarised from them.

        The GRT comes from the bare `show ip route`; every other VRF costs one
        more command, which is why the management router is skipped. The
        commands are the same either way - the whole table is read, used for the
        summary and the next-hop claims, and then discarded unless this run was
        asked to keep it (`keep_routes`, 0027). What that costs is in the README,
        measured: it is the one flag that changes the size of an artifact by an
        order of magnitude.
        """
        by_vrf: dict[str, list[weft.IpRoute]] = {}
        for route in _records(device, output, "routes", weft.parse_ip_routes):
            by_vrf.setdefault(route.vrf or GRT, []).append(route)

        instances = _records(device, output, "vrfs", weft.parse_vrfs)
        for instance in instances:
            if instance.name in NOT_A_VRF:
                continue
            command = self._vrf_routes(instance.name, device.release)
            try:
                text = runner.run(command)
            except Exception as exc:
                device.problems.append(f"{command}: {exc}")
                continue
            result = weft.parse_ip_routes(text, command=command)
            _note_skipped(device, result)
            by_vrf.setdefault(instance.name, []).extend(result.records)

        named = [instance.name for instance in instances if instance.name != "MgmtRouter"]
        for name in by_vrf:
            if name not in named:
                named.append(name)
        device.vrfs = [
            _vrf(name, by_vrf.get(name, []), keep_routes=keep_routes) for name in sorted(named)
        ]
        return by_vrf

    # -------------------------------------------------------------------- claims

    def _claims(
        self,
        device: Device,
        output: dict[str, str],
        bundles: Sequence[Bundle],
        routes: dict[str, list[weft.IpRoute]],
    ) -> list[Claim]:
        claims = [
            *self._isis_claims(device, output),
            *self._lldp_claims(device, output),
            *self._vist_claims(device, output),
            *self._mlt_claims(device, output, bundles),
            *self._route_claims(device, routes),
        ]
        return [claim for claim in claims if claim.identifies_anything()]

    def _isis_claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        """The strongest links there are: both ends are in the fabric's database."""
        in_spbm = bool(_records(device, output, "spbm", weft.parse_spbm_instances))
        tags = ("spbm",) if in_spbm else ()
        return [
            Claim(
                source=Source.ISIS,
                local_port=adjacency.port or adjacency.interface,
                remote_system_id=adjacency.system_id,
                remote_name=adjacency.host_name,
                adjacency_state=adjacency.state,
                tags=tags,
                speed_mbps=_speed_of(device, adjacency.port),
            )
            for adjacency in _records(device, output, "adjacencies", weft.parse_isis_adjacencies)
        ]

    def _lldp_claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        """What the neighbour said about itself. The only source outside the fabric."""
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
            )
            for neighbour in _records(device, output, "lldp", weft.parse_lldp_neighbors)
        ]

    def _vist_claims(self, device: Device, output: dict[str, str]) -> list[Claim]:
        """The vIST pair. Two records say it: the IST itself, by address, and the
        SPBM instance, by system id. Both are reported - whichever resolves wins.
        """
        claims = [
            Claim(source=Source.VIST, remote_address=ist.peer_ip, tags=("vist",))
            for ist in _records(device, output, "vist", weft.parse_virtual_ist)
            if ist.peer_ip
        ]
        for instance in _records(device, output, "spbm", weft.parse_spbm_instances):
            peer = instance.smlt_peer_system_id or ""
            if peer and normalize_mac(peer) != ZERO_MAC:
                claims.append(
                    Claim(
                        source=Source.VIST,
                        remote_system_id=peer,
                        remote_name=_real(instance.smlt_peer_host_name),
                        tags=("vist",),
                    )
                )
        return claims

    def _mlt_claims(
        self, device: Device, output: dict[str, str], bundles: Sequence[Bundle]
    ) -> list[Claim]:
        """One claim per member port of an LACP bundle, identified by the partner.

        Per member rather than per bundle: the bundle is not a port, and this way
        every member link carries its `bundle_id` even where LLDP is off.
        """
        smlt = {bundle.mlt_id: bundle.smlt for bundle in bundles}
        claims: list[Claim] = []
        text = output.get("lacp")
        if text is None:
            return claims
        result = weft.parse_lacp_aggregators(text, command="show lacp interface")
        _note_skipped(device, result)
        for aggregator in result.records:
            partner = normalize_mac(aggregator.partner_system_id)
            if not partner or partner == ZERO_MAC:
                continue
            tags = ("mlt", "smlt") if smlt.get(aggregator.mlt_id) else ("mlt",)
            claims.extend(
                Claim(
                    source=Source.MLT,
                    local_port=member,
                    remote_mac=partner,
                    bundle_id=aggregator.mlt_id,
                    tags=tags,
                    speed_mbps=_speed_of(device, member),
                )
                for member in aggregator.members
            )
        return claims

    def _route_claims(self, device: Device, routes: dict[str, list[weft.IpRoute]]) -> list[Claim]:
        """Next hops, deduplicated. A hint (0005): it is a link only once the
        address resolves to a device netmapper read.

        `local_port` is the L3 interface the route leaves by - `Vlan60`, not a
        front port - which is what the detail panel should say about a hint.
        """
        mine = {address for address in device.addresses if address}
        seen: set[tuple[str, str, str]] = set()
        claims: list[Claim] = []
        for vrf, vrf_routes in sorted(routes.items()):
            for route in vrf_routes:
                next_hop = route.next_hop.strip()
                if next_hop in NO_NEXT_HOP or next_hop in mine:
                    continue
                if route.protocol.lower() in LOCAL_PROTOCOLS:
                    continue
                key = (vrf, route.interface, next_hop)
                if key in seen:
                    continue
                seen.add(key)
                claims.append(
                    Claim(
                        source=Source.ROUTE,
                        local_port=route.interface,
                        remote_address=next_hop,
                        vrf=vrf,
                    )
                )
        return claims

    # ------------------------------------------------------------ fabric members

    def _fabric_members(self, device: Device, output: dict[str, str]) -> list[FabricMember]:
        """Every node in the fabric, from this one session (0006).

        The nickname table is the better record - it carries the nickname - so the
        LSDB only fills in members that have no nickname advertised yet.
        """
        members: dict[str, FabricMember] = {}
        for nickname in _records(device, output, "nicknames", weft.parse_spbm_nicknames):
            members[nickname.system_id] = FabricMember(
                system_id=nickname.system_id,
                host_name=_real(nickname.host_name),
                nickname=_real(nickname.nickname),
                area=_area_name(nickname.area_name),
            )
        for lsp in _records(device, output, "lsdb", weft.parse_isis_lsdb):
            if lsp.system_id in members:
                continue
            members[lsp.system_id] = FabricMember(
                system_id=lsp.system_id,
                host_name=_real(lsp.host_name),
                area=_area_name(None),
            )
        return [members[system_id] for system_id in sorted(members)]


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
    """Record lines the parser could not read - but not an empty table.

    fabric-weft reports a missing table as a skipped line with no text. On a
    switch with no MLT and no vIST that is the honest answer, not a problem, and
    a plan full of "no MLT table" is a plan nobody reads (0005 cuts the other
    way here: a gap is drawn, an absence is not a gap).
    """
    for skipped in result.skipped:
        if skipped.line.strip():
            device.problems.append(f"{result.command}: {skipped.reason}: {skipped.line.strip()}")


def _real(value: str | None) -> str:
    """VOSS prints `N/A` for a field it has no value for; that is not a value."""
    text = (value or "").strip()
    return "" if text.upper() in ("", "N/A", "-") else text


def _area_name(area_name: str | None) -> str:
    name = _real(area_name)
    return "" if name.lower() in RELATIVE_AREAS else name


def _area(device: Device, output: dict[str, str]) -> str:
    """This node's SPB area, as a name a plan can group by.

    Only a configured area *name* counts: HOME and REMOTE are the reader's own
    relation to an area, so grouping by them would put every node in a group
    called "home" and tell nobody anything.
    """
    for nickname in _records(device, output, "nicknames", weft.parse_spbm_nicknames):
        if nickname.system_id == device.system_id:
            name = _area_name(nickname.area_name)
            if name:
                return name
    for settings in _records(device, output, "isis", weft.parse_isis_settings):
        name = _area_name(settings.dynamically_learned_area)
        if name:
            return name
    return device.area


def _addresses(device: Device, output: dict[str, str]) -> None:
    """Every address that is this box, so a next hop or a vIST peer can resolve.

    A vIST peer is named by its IST VLAN address and a next hop by whichever
    interface faces us - neither is the CLIP - so the whole set is kept.
    """
    found: dict[str, None] = {}
    for settings in _records(device, output, "isis", weft.parse_isis_settings):
        for address in (settings.ip_source_address, settings.inband_mgmt_clip_ip):
            if address and address.strip():
                found.setdefault(address.strip(), None)
    for interface in _records(device, output, "ip_interfaces", weft.parse_ip_interfaces):
        if interface.ip_address:
            found.setdefault(interface.ip_address, None)
    device.other_addresses = tuple(
        address for address in sorted(found) if address != device.mgmt_address
    )


def _speed_of(device: Device, port: str | None) -> int | None:
    found = device.port(port) if port else None
    return found.speed_mbps if found else None


def _uptime(uptime: Any) -> str:
    """`show sys-info` gives a timedelta; the inventory layer wants a short word."""
    seconds = int(getattr(uptime, "total_seconds", lambda: 0)())
    if seconds <= 0:
        return ""
    days, rest = divmod(seconds, 86400)
    hours, minutes = divmod(rest // 60, 60)
    return f"{days}d {hours:02d}h{minutes:02d}" if days else f"{hours:02d}h{minutes:02d}"


def _vrf(name: str, routes: Sequence[weft.IpRoute], *, keep_routes: bool = False) -> Vrf:
    prefixes = {route.prefix for route in routes if route.prefix}
    next_hops = {
        route.next_hop.strip()
        for route in routes
        if route.next_hop.strip() not in NO_NEXT_HOP
        and route.protocol.lower() not in LOCAL_PROTOCOLS
    }
    return Vrf(
        name=name,
        has_default_route=any(prefix.startswith("0.0.0.0") for prefix in prefixes),
        prefix_count=len(prefixes),
        next_hops=tuple(sorted(next_hops)),
        routes=_routes(routes) if keep_routes else [],
    )


def _routes(routes: Sequence[weft.IpRoute]) -> list[Route]:
    """One `Route` per prefix, with every next hop the table gives for it.

    A prefix with two equal-cost paths is two rows in `show ip route` and one
    route here, because the question asked of this data is "can this node reach
    it, and does its peer agree", not "how many paths".

    Unlike the summary's `next_hops`, this keeps a local route's next hop as the
    switch prints it - `10.10.10.0/24 ... 10.10.10.3 ... LOC`, the node's own
    address. The summary drops those because a local hop attributes no link.
    Here it is the opposite: if local routes came through with an empty `via`,
    an empty `via` would mean either "this is mine" or "I cannot reach this",
    and the one finding worth making out of per-prefix data needs those apart.
    """
    vias: dict[str, list[str]] = {}
    for route in routes:
        if not route.prefix:
            continue
        hop = route.next_hop.strip()
        known = vias.setdefault(route.prefix, [])
        if hop and hop not in NO_NEXT_HOP and hop not in known:
            known.append(hop)
    return [Route(prefix=prefix, via=tuple(sorted(vias[prefix]))) for prefix in sorted(vias)]


def _service(isid: weft.Isid) -> Service:
    """One `show i-sid` row as the plan keeps it (0025).

    What is kept is the service and its local attachments: the VLAN it is bound
    to here, and the ports and MLTs that are in it here. The customer VLAN tag
    on a port binding is dropped - it is per-port detail that no rule reads and
    every device would carry a row of.
    """
    ports = tuple(binding.port for binding in isid.port_bindings) + tuple(isid.vlan_member_ports)
    mlts = tuple(binding.mlt_id for binding in isid.mlt_bindings) + tuple(isid.vlan_member_mlts)
    return Service(
        isid=isid.isid,
        kind=isid.isid_type or "",
        name=isid.name or "",
        vlan_id=isid.vlan_id,
        ports=tuple(sorted(set(ports), key=port_key)),
        mlts=tuple(sorted(set(mlts))),
    )


def _role(device: Device, isids: Iterable[weft.Isid]) -> Role:
    """BEB when this node has customers on it, BCB when it only carries them.

    Outside the fabric there is nothing here to tell a router from a switch, so
    it is an access switch until some other source says otherwise.
    """
    if not device.system_id:
        return Role.ACCESS
    serves_access = any(
        isid.port_bindings or isid.mlt_bindings or isid.vlan_member_ports or isid.vlan_member_mlts
        for isid in isids
    )
    return Role.BEB if serves_access else Role.BCB


PLATFORM = FabricEngine()
