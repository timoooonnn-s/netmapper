"""`--anonymize`: a plan that can leave the building (0019).

A plan carries host names, addresses, serials and the whole topology, and it is
produced on a jump host to be carried to a notebook and - realistically - mailed
on. switch-migrator solved this for raw captures in 961 lines, because raw text
has to keep its column widths. Here it is much easier: a plan is structured, so
every field that is identity is known by name and nothing has to be guessed out
of free text.

What is replaced: host names, every address, serial numbers, the host part of
every MAC, IS-IS system ids, site labels, VRF names, bundle and port
descriptions, service names, and who ran the run and where. What is kept:
everything that is topology or hardware - models, releases, port numbers,
speeds, VLAN ids, I-SID numbers, nicknames, MLT ids, the OUI half of a MAC (the
vendor is on the plan on purpose, 0005) and every link, finding and piece of
evidence.

Two things make the result checkable rather than hoped for.

*One mapping per run.* The same name always becomes the same pseudonym, so an
LLDP neighbour still matches the other switch's own name and the picture still
reads as a network. Addresses keep their subnets: two hosts of one /24 land in
one /24.

*A sweep afterwards.* `leaks` serialises the anonymised plan and looks for every
value that was replaced. A survivor is a leak, with the value and where it
turned up, and the CLI refuses to write the file.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import re
import secrets
from dataclasses import dataclass, field, replace

from .model import (
    Device,
    Evidence,
    Finding,
    Link,
    Plan,
    Port,
    RunInfo,
    Vrf,
    normalize_mac,
    plan_to_jsonable,
    short_name,
)

# Routing instances every VOSS box has. Not identity, and renaming them would
# make the routing layer unreadable.
KEPT_VRFS = frozenset({"GlobalRouter", "MgmtRouter"})

# What a run says about where it ran. Replaced outright: 0019 says no user name,
# host name or path from the jump host appears inside any file that leaves it.
RAN_AS = "a network engineer"
RAN_ON = "a jump host"

MAC_IN_TEXT = re.compile(r"\b[0-9a-fA-F]{2}(?::[0-9a-fA-F]{2}){5}\b")
SYSTEM_ID_IN_TEXT = re.compile(r"\b[0-9a-fA-F]{4}(?:\.[0-9a-fA-F]{4}){2}\b")
LETTERS = "abcdefghijklmnopqrstuvwxyz"


@dataclass
class Vault:
    """One run's mapping. Deterministic for a given key, random without one."""

    key: bytes = field(default_factory=lambda: secrets.token_bytes(16))
    _names: dict[str, str] = field(default_factory=dict)
    _addresses: dict[str, str] = field(default_factory=dict)
    _networks: dict[str, int] = field(default_factory=dict)
    _macs: dict[str, str] = field(default_factory=dict)
    _system_ids: dict[str, str] = field(default_factory=dict)
    _serials: dict[str, str] = field(default_factory=dict)
    _sites: dict[str, str] = field(default_factory=dict)
    _vrfs: dict[str, str] = field(default_factory=dict)
    _services: dict[str, str] = field(default_factory=dict)

    # ------------------------------------------------------------ one value each

    def name(self, raw: str) -> str:
        """A host name becomes `sw-01`, the same one every time it turns up."""
        key = short_name(raw)
        if not key:
            return ""
        if key not in self._names:
            self._names[key] = f"sw-{len(self._names) + 1:02d}"
        return self._names[key]

    def address(self, raw: str) -> str:
        """An address keeps its subnet: one /24 in, one /24 out."""
        text = (raw or "").strip()
        if not text:
            return ""
        if text in self._addresses:
            return self._addresses[text]
        try:
            address = ipaddress.ip_address(text)
        except ValueError:
            return self.opaque(text)
        if address.version == 6:
            replacement = f"fd00::{self._digest(text) % 0x10000:x}"
        else:
            network = str(ipaddress.ip_network(f"{text}/24", strict=False))
            index = self._networks.setdefault(network, len(self._networks) + 1)
            host = int(str(address).rsplit(".", maxsplit=1)[-1])
            replacement = f"10.{index % 250}.{(index // 250) % 250}.{host}"
        self._addresses[text] = replacement
        return replacement

    def prefix(self, raw: str) -> str:
        """A route's prefix, keeping its length: `10.1.2.0/24` -> `10.7.0.0/24`.

        The default route is nobody's address and stays as it is - replacing
        `0.0.0.0/0` would make a plan unreadable for no gain. Everything else
        goes through `address`, so a prefix and an interface in the same subnet
        land in the same subnet afterwards, and the sweep sees both (0019).
        """
        text = (raw or "").strip()
        if not text:
            return ""
        network, slash, length = text.partition("/")
        if not slash:
            return self.address(text)
        if network in {"0.0.0.0", "::"}:
            return text
        return f"{self.address(network)}/{length}"

    def mac(self, raw: str) -> str:
        """The vendor half stays - it is on the plan on purpose (0005)."""
        normalized = normalize_mac(raw)
        if not normalized:
            return ""
        if normalized not in self._macs:
            tail = self._digest(normalized)
            octets = [(tail >> shift) & 0xFF for shift in (0, 8, 16)]
            self._macs[normalized] = ":".join(
                [*normalized.split(":")[:3], *(f"{octet:02x}" for octet in octets)]
            )
        return self._macs[normalized]

    def system_id(self, raw: str) -> str:
        """`0c52.cf92.0084` is a MAC with dots in it, so it goes the same way."""
        text = (raw or "").strip().lower()
        if not text:
            return ""
        if text not in self._system_ids:
            flat = self.mac(text.replace(".", "")) or ""
            groups = flat.replace(":", "")
            self._system_ids[text] = (
                ".".join(groups[i : i + 4] for i in range(0, 12, 4))
                if groups
                else self.opaque(text)
            )
        return self._system_ids[text]

    def serial(self, raw: str) -> str:
        text = (raw or "").strip()
        if not text:
            return ""
        if text not in self._serials:
            self._serials[text] = f"SN-{self._digest(text) % 0xFFFFFF:06X}"
        return self._serials[text]

    def site(self, raw: str) -> str:
        text = (raw or "").strip()
        if not text:
            return ""
        if text not in self._sites:
            index = len(self._sites)
            self._sites[text] = f"site-{LETTERS[index % len(LETTERS)]}"
        return self._sites[text]

    def vrf(self, raw: str) -> str:
        text = (raw or "").strip()
        if not text or text in KEPT_VRFS:
            return text
        if text not in self._vrfs:
            self._vrfs[text] = f"vrf-{len(self._vrfs) + 1}"
        return self._vrfs[text]

    def service(self, raw: str) -> str:
        """An I-SID's name. The number is topology and stays; the name is not.

        `ISID-20040` says nothing, but a service is as often called after the
        customer, the floor or the project that paid for it, and those are the
        reason this flag exists (0019).
        """
        text = (raw or "").strip()
        if not text:
            return ""
        if text not in self._services:
            self._services[text] = f"service-{len(self._services) + 1}"
        return self._services[text]

    # ----------------------------------------------------------------- free text

    def scrub(self, text: str) -> str:
        """Replace everything learned, longest value first, in free text.

        Longest first because a short name is often a prefix of a long one, and
        a MAC or a system id that was never learned is masked rather than left:
        an address-shaped string in a sentence is identity whatever produced it.
        """
        if not text:
            return ""
        scrubbed = text
        for original, replacement in sorted(self.learned().items(), key=lambda p: -len(p[0])):
            if original:
                scrubbed = scrubbed.replace(original, replacement)
        scrubbed = MAC_IN_TEXT.sub(lambda m: self.mac(m.group(0)), scrubbed)
        return SYSTEM_ID_IN_TEXT.sub(lambda m: self.system_id(m.group(0)), scrubbed)

    def learned(self) -> dict[str, str]:
        """Every value replaced so far, original -> replacement, for the sweep."""
        learned: dict[str, str] = {}
        for mapping in (
            self._addresses,
            self._macs,
            self._system_ids,
            self._serials,
            self._sites,
            self._vrfs,
            self._services,
        ):
            learned.update(mapping)
        learned.update(self._names)
        return learned

    # -------------------------------------------------------------------- inside

    def _digest(self, value: str) -> int:
        mac = hmac.new(self.key, value.encode(), hashlib.sha256).digest()
        return int.from_bytes(mac[:8], "big")

    def opaque(self, value: str) -> str:
        """For a value with no shape worth keeping: a short, stable stand-in."""
        return f"x-{self._digest(value) % 0xFFFF:04x}"


def anonymize(plan: Plan, vault: Vault | None = None) -> tuple[Plan, Vault]:
    """An anonymised copy of a plan, and the mapping that produced it.

    The copy is a new `Plan`: the original is still on the jump host, where the
    real names are the point, and drift compares the real ones (0014).
    """
    vault = vault or Vault()

    # Names, addresses, serials and MACs first, so every device id is mapped
    # before anything that refers to one is rewritten.
    devices = [_device(device, vault) for device in plan.devices.values()]
    ids = {old.id: new.id for old, new in zip(plan.devices.values(), devices, strict=True)}
    for device in devices:
        device.vist_peer = ids.get(device.vist_peer, "")
        device.evidence = [_evidence(item, vault, ids) for item in device.evidence]
        device.problems = [vault.scrub(problem) for problem in device.problems]

    return (
        Plan(
            run=_run(plan.run, vault),
            devices={device.id: device for device in devices},
            links=[_link(link, vault, ids) for link in plan.links],
            findings=[_finding(finding, vault, ids) for finding in plan.findings],
        ),
        vault,
    )


def leaks(plan: Plan, vault: Vault) -> list[str]:
    """Every replaced value that still appears in the anonymised plan.

    This is the check that makes `--anonymize` a promise rather than an
    intention. The CLI writes nothing when this list is not empty.
    """
    text = json.dumps(plan_to_jsonable(plan))
    return sorted(
        f"{original} -> {replacement} (still present)"
        for original, replacement in vault.learned().items()
        if original and original != replacement and original in text
    )


# ------------------------------------------------------------------ one of each


def _device(device: Device, vault: Vault) -> Device:
    name = vault.name(device.name)
    address = vault.address(device.mgmt_address)
    system_id = vault.system_id(device.system_id)
    new = replace(
        device,
        id="",
        name=name,
        mgmt_address=address,
        system_id=system_id,
        base_mac=vault.mac(device.base_mac),
        serial=vault.serial(device.serial),
        site=vault.site(device.site),
        other_addresses=tuple(vault.address(other) for other in device.other_addresses),
        description=vault.scrub(device.description),
        ports=[_port(port, vault) for port in device.ports],
        bundles=[replace(bundle, name=f"mlt-{bundle.mlt_id}") for bundle in device.bundles],
        services=[replace(s, name=vault.service(s.name)) for s in device.services],
        vrfs=[_vrf(vrf, vault) for vrf in device.vrfs],
        evidence=list(device.evidence),
        problems=list(device.problems),
    )
    # The same rule the real plan uses: system id, else address, else name.
    new.id = system_id or address or name or vault.opaque(device.id)
    return new


def _port(port: Port, vault: Vault) -> Port:
    return replace(
        port,
        description=vault.scrub(port.description),
        mac=vault.mac(port.mac),
    )


def _vrf(vrf: Vrf, vault: Vault) -> Vrf:
    return replace(
        vrf,
        name=vault.vrf(vrf.name),
        next_hops=tuple(vault.address(hop) for hop in vrf.next_hops),
        routes=[
            replace(
                route,
                prefix=vault.prefix(route.prefix),
                via=tuple(vault.address(hop) for hop in route.via),
            )
            for route in vrf.routes
        ],
    )


def _evidence(evidence: Evidence, vault: Vault, ids: dict[str, str]) -> Evidence:
    return replace(
        evidence,
        reported_by=ids.get(evidence.reported_by, ""),
        detail=vault.scrub(evidence.detail),
    )


def _link(link: Link, vault: Vault, ids: dict[str, str]) -> Link:
    a, b = ids.get(link.a, link.a), ids.get(link.b, link.b)
    a_port, b_port = link.a_port, link.b_port
    if b < a:  # the orientation rule survives the renaming (`model.Link`)
        a, b, a_port, b_port = b, a, b_port, a_port
    return replace(
        link,
        a=a,
        b=b,
        a_port=a_port,
        b_port=b_port,
        reported_by=tuple(ids.get(reporter, reporter) for reporter in link.reported_by),
        vrfs=tuple(vault.vrf(vrf) for vrf in link.vrfs),
    )


def _finding(finding: Finding, vault: Vault, ids: dict[str, str]) -> Finding:
    return replace(
        finding,
        title=vault.scrub(finding.title),
        evidence=vault.scrub(finding.evidence),
        advice=vault.scrub(finding.advice),
        devices=tuple(ids.get(device_id, device_id) for device_id in finding.devices),
    )


def _run(run: RunInfo, vault: Vault) -> RunInfo:
    return replace(
        run,
        seed=vault.scrub(run.seed) if run.seed else "",
        ran_as=RAN_AS if run.ran_as else "",
        host=RAN_ON if run.host else "",
        anonymized=True,
    )
