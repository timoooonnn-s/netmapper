"""The topology netmapper draws: devices, the links between them, and why it
believes each one is there.

Three rules shape this module.

*Nothing is on the plan without a reason attached.* Every device and every link
carries the `Source` that produced it, so the renderers can draw a hint
differently from a fact and `netmapper show` can say who claimed what
(decision 0005).

*Only what a layer asks for.* A device holds what the four layers of decision
0015 render and nothing else. Volatile tables - MAC and ARP - are deliberately
absent: `netmapper find` reads them live, because a MAC table from this morning
is worse than no MAC table (decision 0022).

*The snapshot is the schema.* These dataclasses serialise to the run JSON, so
field names are part of the interface and `SCHEMA_VERSION` moves when they do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, fields, is_dataclass
from enum import StrEnum
from typing import Any, Self

SCHEMA_VERSION = 5


class Source(StrEnum):
    """Where the belief came from, strongest first. The order is the trust order."""

    ISIS = "isis"  # SPB adjacency: both ends agree, in the fabric's own database
    LLDP = "lldp"  # the neighbour said so on that port
    VIST = "vist"  # a vIST peering, from the SPBM instance or show virtual-ist
    MLT = "mlt"  # a link bundle, from the MLT table
    ROUTE = "route"  # a next hop that resolves to a device we know
    ARP = "arp"  # an address seen on a port
    FDB = "fdb"  # a MAC seen on a port
    PING = "ping"  # it answered ICMP and nothing else
    NAME = "name"  # its host name matches a pattern in netmapper.toml - a convention

    @property
    def confidence(self) -> float:
        return _CONFIDENCE[self]

    @property
    def authoritative(self) -> bool:
        """True when both ends of the link agree by construction."""
        return self in (Source.ISIS, Source.VIST, Source.MLT)


_CONFIDENCE = {
    Source.ISIS: 1.0,
    Source.LLDP: 0.95,
    Source.VIST: 0.9,
    Source.MLT: 0.9,
    Source.ROUTE: 0.5,
    Source.ARP: 0.4,
    Source.FDB: 0.4,
    Source.PING: 0.1,
    # Last on purpose, and below "it answered a ping": a naming convention is
    # the only source in this list that nothing on the network produced.
    Source.NAME: 0.05,
}


class Status(StrEnum):
    """How well netmapper knows a device."""

    READ = "read"  # logged in, collected
    SEEN = "seen"  # a neighbour described it; never logged in
    UNREACHABLE = "unreachable"  # no ICMP: nothing at that address answered at all
    REFUSED = "refused"  # answered, but the login did not
    FAILED = "failed"  # answered ICMP; the session never opened, or it broke


class Role(StrEnum):
    """What the device is in this network, as far as it can be told."""

    BEB = "beb"  # SPB backbone edge: fabric member with access I-SIDs
    BCB = "bcb"  # SPB backbone core: fabric member, transit only
    ACCESS = "access"  # a switch outside the fabric
    ROUTER = "router"
    FIREWALL = "firewall"
    LOADBALANCER = "loadbalancer"
    UNKNOWN = "unknown"


MAC_HEX = re.compile(r"[^0-9a-f]")


def host_of(device: Device) -> str:
    """What to dial. The management address, else any address, else the name.

    The name last and bare: a short host name is what resolves on this estate's
    jump host, and netmapper adds no domain of its own.
    """
    return next((address for address in device.addresses if address), "") or short_name(device.name)


def normalize_mac(raw: str | None) -> str:
    """Any MAC notation to `aa:bb:cc:dd:ee:ff`; empty when it is not one."""
    hexs = MAC_HEX.sub("", (raw or "").lower())
    if len(hexs) != 12:
        return ""
    return ":".join(hexs[i : i + 2] for i in range(0, 12, 2))


def short_name(raw: str | None) -> str:
    """Lowercased host name without its domain, for matching across devices."""
    return (raw or "").strip().strip('"').split(".")[0].lower()


@dataclass
class Evidence:
    """One device's claim about something. What makes a `SEEN` device explainable."""

    source: Source
    reported_by: str = ""  # device id that said it
    on_port: str = ""  # the port it said it on
    detail: str = ""  # the raw-ish thing it said, for the detail panel

    def describe(self) -> str:
        where = f"{self.reported_by} {self.on_port}".strip()
        return f"{self.source} from {where}" if where else str(self.source)


@dataclass
class Port:
    """A front port, for the physical layer."""

    name: str
    description: str = ""  # the operator's name for it, from `show int gig name`
    media: str = ""  # what the transceiver is, from `show int gig interface`
    admin_up: bool | None = None
    oper_up: bool | None = None
    speed_mbps: int | None = None
    mac: str = ""
    mlt_id: int | None = None
    # How many things LLDP saw on this port that are not network gear: a phone,
    # a printer, a server. A count and nothing else - what they are is endpoint
    # data, which is `find`'s to answer live and never the snapshot's (0022,
    # 0036). Zero is "nothing seen", not "nothing there".
    endpoints: int = 0


@dataclass
class Bundle:
    """An MLT, and whether it is split across a vIST pair (SMLT)."""

    mlt_id: int
    name: str = ""
    members: tuple[str, ...] = ()
    smlt: bool = False
    lacp_up: bool | None = None


@dataclass
class Service:
    """An I-SID as one device sees it: what it is, and what is attached here.

    The I-SID number is the same number on every node in the fabric - that is
    what an I-SID is - so what this records is the local half: which VLAN it is
    bound to here, and which customer-facing ports and MLTs attach to it here.
    Two nodes disagreeing about either is a fabric fault nobody sees from one
    switch (0025).

    This is configuration, not endpoint data: it says a port is in a service,
    never what is plugged into it. 0022 is unaffected.
    """

    isid: int
    kind: str = ""  # CVLAN, ELAN, ELINE... as the switch spells it
    name: str = ""
    vlan_id: int | None = None
    ports: tuple[str, ...] = ()  # UNI ports attached to it here
    mlts: tuple[int, ...] = ()  # MLTs attached to it here

    @property
    def attached(self) -> bool:
        """Does anything actually hang off this service on this node?"""
        return bool(self.ports or self.mlts)


@dataclass
class Route:
    """One prefix in a VRF, and where the node that holds it sends that prefix.

    Only present when a run was asked for it (`--with-routes`, 0027). Empty
    `via` means the node has the prefix and nothing to forward it to - which is
    the thing worth finding, and the reason the next hop is kept at all.
    """

    prefix: str
    via: tuple[str, ...] = ()


@dataclass
class Vrf:
    """A routing instance, for the routing layer.

    The summary is always here and is what the rules and the renderers read.
    `routes` is the verbose form: empty unless the run was asked for it, because
    at estate size it is an order of magnitude more data than the rest of the
    plan put together (0027).
    """

    name: str
    has_default_route: bool = False
    prefix_count: int = 0
    next_hops: tuple[str, ...] = ()  # deduplicated, to attribute VRFs to links
    routes: list[Route] = field(default_factory=list)


@dataclass
class Device:
    """A node on the plan.

    `id` is stable across runs and is what links refer to: the SPB system id
    where there is one, else the management address, else the host name. Picked
    in that order because a fabric node keeps its system id when its management
    address changes.
    """

    id: str
    name: str = ""
    mgmt_address: str = ""
    status: Status = Status.SEEN
    role: Role = Role.UNKNOWN
    evidence: list[Evidence] = field(default_factory=list)

    # identity, for the inventory layer
    platform: str = ""  # "fabric_engine", "boss", "junos", ""
    vendor: str = ""
    model: str = ""
    release: str = ""
    serial: str = ""
    uptime: str = ""
    base_mac: str = ""
    description: str = ""  # sysDescr, or the LLDP system description

    # placement, for grouping
    site: str = ""
    area: str = ""  # SPB area
    system_id: str = ""  # xxxx.xxxx.xxxx
    nickname: str = ""

    # the layers
    ports: list[Port] = field(default_factory=list)
    bundles: list[Bundle] = field(default_factory=list)
    vrfs: list[Vrf] = field(default_factory=list)
    isids: tuple[int, ...] = ()  # every I-SID this node knows, sorted
    services: list[Service] = field(default_factory=list)  # and what each one is (0025)
    vist_peer: str = ""  # device id of the vIST partner
    other_addresses: tuple[str, ...] = ()  # more addresses that are this box

    problems: list[str] = field(default_factory=list)  # collection trouble, per step

    @property
    def label(self) -> str:
        return self.name or self.mgmt_address or self.id

    @property
    def in_fabric(self) -> bool:
        return bool(self.system_id)

    @property
    def addresses(self) -> tuple[str, ...]:
        first = (self.mgmt_address,) if self.mgmt_address else ()
        return first + self.other_addresses

    def port(self, name: str) -> Port | None:
        return next((p for p in self.ports if p.name == name), None)


@dataclass
class Link:
    """A link between two devices.

    Oriented so `a` sorts before `b`, so one physical link is one record however
    many devices reported it and in whichever order.
    """

    a: str
    b: str
    a_port: str = ""
    b_port: str = ""
    sources: tuple[Source, ...] = ()
    reported_by: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()  # spbm, vist, smlt, mlt
    speed_mbps: int | None = None
    adjacency_state: str = ""  # IS-IS, when there is one
    vrfs: tuple[str, ...] = ()  # VRFs whose next hops cross this link
    bundle_id: int | None = None

    @property
    def confidence(self) -> float:
        return max((s.confidence for s in self.sources), default=0.0)

    @property
    def best_source(self) -> Source | None:
        return min(self.sources, key=lambda s: -s.confidence, default=None)

    @property
    def one_sided(self) -> bool:
        """Only one end ever mentioned it, and no authoritative source backs it."""
        return len(set(self.reported_by)) < 2 and not any(s.authoritative for s in self.sources)

    def ends(self) -> frozenset[str]:
        return frozenset((self.a, self.b))

    def port_on(self, device_id: str) -> str:
        return self.a_port if device_id == self.a else self.b_port

    def other_end(self, device_id: str) -> str:
        return self.b if device_id == self.a else self.a


@dataclass
class Finding:
    """Something worth annotating on the plan."""

    rule: str
    severity: str  # critical | warning | info
    title: str
    devices: tuple[str, ...] = ()
    evidence: str = ""
    advice: str = ""


SEVERITY_ORDER = {"critical": 0, "warning": 1, "info": 2}


def _seed_key(seed: str) -> str:
    """A seed as a comparison key. An address or a name, typed by a person."""
    return seed.strip().lower()


@dataclass(frozen=True)
class Bounds:
    """The limits one run was given - the question it was asked.

    A hop count, a site filter or a dial pattern is not a fact about the
    network; it is a fact about what somebody asked for. `drift` compares
    answers, so it has to know the two runs answered the *same* question: a
    sweep of the estate and a one-login look at a single switch are both
    correct plans, and comparing them reports the whole network vanishing.

    The run already prints all of this before it opens a session (0036). This
    is the same numbers, written down, because a limit nobody recorded is a
    limit nobody can account for afterwards.

    Derived from `scope.Options` and from nothing else, so there is one
    definition of what a run's limits were.
    """

    max_hops: int | None = None
    expand_hops: int = 2
    max_sessions: int = 200
    read_fabric: bool = True
    seed_site_only: bool = False
    with_endpoints: bool = False
    keep_routes: bool = False
    areas: tuple[str, ...] = ()
    sites: tuple[str, ...] = ()
    dial_only: tuple[str, ...] = ()
    dial_never: tuple[str, ...] = ()
    # On the record, and deliberately not in `coverage` below: these three
    # change how long a run takes, not what it is allowed to reach. A budget
    # that went unspent changed nothing, and one that was spent stopped the
    # run - which `RunInfo.complete` already catches.
    budget_seconds: float = 0.0
    workers: int = 4
    pace: float = 0.0

    @property
    def coverage(self) -> tuple[Any, ...]:
        """The part of the limits that decides *which devices can be on a plan*.

        Two runs with an equal coverage key asked the same question, so a
        difference between them is the network having changed. That is the
        whole purpose of this class, and the reason it is compared as a key
        rather than field by field: a new limit added to this dataclass and
        forgotten here would silently widen what drift is willing to compare.
        """
        return (
            self.max_hops,
            self.expand_hops,
            self.max_sessions,
            self.read_fabric,
            self.seed_site_only,
            self.with_endpoints,
            self.keep_routes,
            self.areas,
            self.sites,
            self.dial_only,
            self.dial_never,
        )


@dataclass
class RunInfo:
    """What this run was, so a plan can say where it came from."""

    run_id: str
    started: str
    finished: str = ""
    seed: str = ""
    ran_as: str = ""  # who to ask about the logins in the audit trail (0021)
    host: str = ""  # where it ran
    tool_version: str = ""
    schema_version: int = SCHEMA_VERSION
    counts: dict[str, int] = field(default_factory=dict)
    anonymized: bool = False
    # Why the run stopped before it ran out of devices, if it did: the time
    # budget, somebody declining a wave, or ctrl-c. Empty means it finished.
    # A plan with this set is still a plan - it says so on itself (0036).
    stopped: str = ""
    # The run this one carried on from, if it did: `--continue` (0043). The
    # chain is kept so a plan can say it is not one sweep of the estate.
    continued_from: str = ""
    # The limits this run was given. Set by `Discovery` from the options it
    # actually ran with, so it is the run's own account of itself.
    bounds: Bounds = field(default_factory=Bounds)
    # Who started it: a person, or a scheduler. Not part of whether two runs
    # may be compared - the bounds decide that - but it is what retention and
    # the index need, and "was that you at 03:12?" has a better answer with it.
    trigger: str = "manual"  # manual | scheduled
    # A name somebody gave this run, so it can be found and kept: "before the
    # core swap", "2026-Q4 audit". Retention keeps a labelled run.
    label: str = ""

    @property
    def complete(self) -> bool:
        return not self.stopped

    def comparable_to(self, other: RunInfo) -> str:
        """Empty when `other` may be used as this run's baseline, else why not.

        Two conditions, and both are about the question rather than the answer.
        A plan is a walk out from one switch (0043), so two walks from
        different seeds cover different estates. And two walks under different
        limits answered different questions, however similar they look.
        """
        if _seed_key(self.seed) != _seed_key(other.seed):
            return f"it started from {other.seed or 'an unknown seed'}, not {self.seed}"
        if self.bounds.coverage != other.bounds.coverage:
            return "it was run with different limits"
        return ""


@dataclass
class Plan:
    """One run: the whole topology and what was found in it."""

    run: RunInfo
    devices: dict[str, Device] = field(default_factory=dict)
    links: list[Link] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def device(self, device_id: str) -> Device | None:
        return self.devices.get(device_id)

    def links_of(self, device_id: str) -> list[Link]:
        return [link for link in self.links if device_id in (link.a, link.b)]

    def neighbours(self, device_id: str) -> list[str]:
        return [link.other_end(device_id) for link in self.links_of(device_id)]

    def read_devices(self) -> list[Device]:
        return [d for d in self.devices.values() if d.status is Status.READ]

    def find_device(self, reference: str) -> Device | None:
        """Resolve a device by id, address, or host name - exactly, then loosely.

        A name may arrive with its domain on it, because that is how it comes
        out of DNS and out of somebody's notes, so the host part is what is
        compared.
        """
        wanted = reference.strip().lower()
        bare = short_name(reference)
        for device in self.devices.values():
            if wanted in (device.id.lower(), *(a.lower() for a in device.addresses)):
                return device
            if bare and bare == short_name(device.name):
                return device
        matches = [d for d in self.devices.values() if wanted in d.label.lower()]
        return matches[0] if len(matches) == 1 else None


# ----------------------------------------------------------------- serialisation
#
# Hand-rolled rather than asdict()/pydantic: the run JSON is read by `find` and
# drift, and by whatever reads a snapshot next year, so it stays plain and the
# enums stay strings. Tuples come back as tuples so equality in the tests means
# what it looks like.


def to_jsonable(value: Any) -> Any:
    if is_dataclass(value) and not isinstance(value, type):
        return {f.name: to_jsonable(getattr(value, f.name)) for f in fields(value)}
    if isinstance(value, StrEnum):
        return str(value)
    if isinstance(value, dict):
        return {k: to_jsonable(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [to_jsonable(v) for v in value]
    return value


def _build(cls: type, raw: Any) -> Any:
    """Rebuild one dataclass, dropping fields this version does not know."""
    if not isinstance(raw, dict):
        raise TypeError(f"{cls.__name__}: expected an object, got {type(raw).__name__}")
    kwargs: dict[str, Any] = {}
    for f in fields(cls):
        if f.name not in raw:
            continue
        kwargs[f.name] = _coerce(f.type, raw[f.name])
    return cls(**kwargs)


_ENUMS: dict[str, type[StrEnum]] = {"Source": Source, "Status": Status, "Role": Role}
_NESTED: dict[str, type] = {
    "Bounds": Bounds,
    "Evidence": Evidence,
    "Port": Port,
    "Bundle": Bundle,
    "Service": Service,
    "Route": Route,
    "Vrf": Vrf,
    "Device": Device,
    "Link": Link,
    "Finding": Finding,
}


def _coerce(annotation: Any, raw: Any) -> Any:
    """Turn JSON back into the annotated type.

    The annotations in this module are a small, closed set - a scalar, an enum, a
    list or tuple of one nested dataclass, or an optional scalar - so matching on
    the annotation text is enough and needs no typing introspection.
    """
    text = annotation if isinstance(annotation, str) else getattr(annotation, "__name__", "")
    for name, enum_cls in _ENUMS.items():
        if text.startswith((f"tuple[{name}", f"list[{name}")):
            return tuple(enum_cls(v) for v in raw)
        if text.startswith(name):
            return enum_cls(raw)
    for name, nested in _NESTED.items():
        if text.startswith((f"list[{name}", f"tuple[{name}")):
            items = [_build(nested, item) for item in raw]
            return items if text.startswith("list[") else tuple(items)
        if text == name:  # a bare nested dataclass, as `RunInfo.bounds` is
            return _build(nested, raw)
    if text.startswith("tuple["):
        return tuple(raw)
    return raw


def run_from_jsonable(raw: dict[str, Any]) -> RunInfo:
    """Just the run block of a snapshot, for a caller that needs no devices."""
    run: RunInfo = _build(RunInfo, raw["run"])
    return run


def plan_from_jsonable(raw: dict[str, Any]) -> Plan:
    run = _build(RunInfo, raw["run"])
    devices = {d["id"]: _build(Device, d) for d in raw.get("devices", [])}
    links = [_build(Link, link) for link in raw.get("links", [])]
    findings = [_build(Finding, f) for f in raw.get("findings", [])]
    return Plan(run=run, devices=devices, links=links, findings=findings)


def plan_to_jsonable(plan: Plan) -> dict[str, Any]:
    return {
        "run": to_jsonable(plan.run),
        "devices": [to_jsonable(d) for d in plan.devices.values()],
        "links": [to_jsonable(link) for link in plan.links],
        "findings": [to_jsonable(f) for f in plan.findings],
    }


@dataclass
class Sighting:
    """Where `netmapper find` found something. Not part of a plan - see 0022."""

    mac: str
    device_id: str
    device_label: str
    port: str
    vlan_id: int | None = None
    isid: int | None = None
    ip_address: str = ""
    learned_locally: bool = True  # False when the FDB pointed through the fabric
    via_tunnel: str = ""  # the remote node the FDB named, when it did
    hops: tuple[str, ...] = ()  # the devices asked to get here, in order

    def with_hop(self, device_label: str) -> Self:
        self.hops = (*self.hops, device_label)
        return self
