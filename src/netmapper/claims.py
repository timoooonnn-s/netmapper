"""What a neighbour said about a device, and what it means.

A `Claim` is one line of somebody else's table: an LLDP neighbour, an IS-IS
adjacency, a next hop. `platforms` hands them over without resolving anything
and `collect` decides what to do with them; this module is the part in the
middle that is pure - reading a capability field, giving an unread device a
stable id, folding a claim onto the link it belongs to.

Pure on purpose. The capability parser is the one piece of string handling in
netmapper that has silently changed what a whole run reads: it understood
VOSS's `Br / Rt` and not BOSS's `rB / rB`, so for months an ERS's neighbours
were classed as neither gear nor endpoint and netmapper never crawled through
one (0036). It has a table and a parametrised test now, and both are here where
they can be read side by side.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .model import Device, Link, normalize_mac, short_name
from .platforms.base import Claim

# LLDP capabilities worth a login attempt: a bridge or a router. The strings are
# what VOSS prints - `Br / Rt`, `Br / Br` - lower-cased and split on non-letters.
# What LLDP capability fields mean, in the two notations this estate speaks.
# Words first (VOSS: `Br / Rt`), then single letters for anything short that is
# not a word (BOSS: `rB / rB`, Cisco's legend: B bridge, R router, T telephone,
# W WLAN AP, P repeater, S station, C DOCSIS, O other, H host).
CAPABILITY_WORDS = {
    "br": "bridge",
    "bridge": "bridge",
    "switch": "bridge",
    "rt": "router",
    "rtr": "router",
    "router": "router",
    "telephone": "telephone",
    "phone": "telephone",
    "station": "station",
    "host": "station",
    "wlan": "wlan",
    "ap": "wlan",
    "repeater": "repeater",
    "docsis": "docsis",
    "other": "other",
}
CAPABILITY_LETTERS = {
    "b": "bridge",
    "r": "router",
    "t": "telephone",
    "s": "station",
    "h": "station",
    "w": "wlan",
    "p": "repeater",
    "c": "docsis",
    "o": "other",
}
# Worth a login: it routes or it bridges.
GEAR_CAPABILITIES = frozenset({"bridge", "router"})
# Not infrastructure, whatever else it also claims to be: on no layer (0007),
# and `find` is what answers where they are plugged in (0022).
ENDPOINT_CAPABILITIES = frozenset({"telephone", "station", "wlan", "docsis"})


@dataclass
class Reported:
    """One claim and the device that made it.

    The device, not its id: a device is re-keyed when it turns out to have a
    system id, and a claim must not be left pointing at the name it had before.
    """

    by: Device
    claim: Claim


def absorb_link(links: list[Link], source: Device, target: Device, claim: Claim) -> None:
    """Put one claim onto the link it belongs to, creating it if there is none."""
    a, b = sorted((source.id, target.id))
    reversed_ends = a != source.id
    a_port = claim.remote_port if reversed_ends else claim.local_port
    b_port = claim.local_port if reversed_ends else claim.remote_port

    link = next(
        (
            candidate
            for candidate in links
            if candidate.ends() == frozenset((a, b))
            and _fits(candidate.a_port, a_port)
            and _fits(candidate.b_port, b_port)
        ),
        None,
    )
    if link is None:
        link = Link(a=a, b=b)
        links.append(link)

    link.a_port = link.a_port or a_port
    link.b_port = link.b_port or b_port
    link.sources = (*link.sources, claim.source)
    link.reported_by = (*link.reported_by, source.id)
    link.tags = (*link.tags, *claim.tags)
    link.speed_mbps = link.speed_mbps or claim.speed_mbps
    link.adjacency_state = link.adjacency_state or claim.adjacency_state
    link.bundle_id = link.bundle_id if link.bundle_id is not None else claim.bundle_id
    if claim.vrf:
        link.vrfs = (*link.vrfs, claim.vrf)


def _fits(known: str, claimed: str) -> bool:
    """Two ports describe the same end when either is unknown or they agree."""
    return not known or not claimed or known == claimed


def order(report: Reported) -> tuple[float, str, str]:
    """Stable, and strongest source first, so a run is identical run to run."""
    return (-report.claim.source.confidence, report.by.id, report.claim.local_port)


def claim_id(claim: Claim) -> str:
    """A stable id for a device nobody has logged in to.

    The MAC before the address: an unreadable box keeps its chassis MAC and may
    well get a new address from DHCP between two runs, and drift compares ids.
    """
    return (
        claim.remote_system_id
        or normalize_mac(claim.remote_mac)
        or claim.remote_address
        or short_name(claim.remote_name)
    )


def _capabilities(text: str) -> frozenset[str]:
    """What a device said it is, out of the two notations this estate uses.

    VOSS writes words: `Br / Rt`, supported on the left of the slash, enabled on
    the right. BOSS writes IEEE flag letters: `rB / rB` is router-capable and
    bridging, which is a switch - and which the old word match read as neither,
    so netmapper never crawled through an ERS's neighbours (0036 fixed this).
    Case is not load-bearing here: supported or enabled, it is a bridge.
    """
    said: set[str] = set()
    for token in re.split(r"[^a-zA-Z]+", text.lower()):
        if not token:
            continue
        if token in CAPABILITY_WORDS:
            said.add(CAPABILITY_WORDS[token])
        elif len(token) <= 3:  # a flag field: one letter per capability
            said.update(
                CAPABILITY_LETTERS[letter] for letter in token if letter in CAPABILITY_LETTERS
            )
    return frozenset(said)


def is_network_gear(capabilities: str) -> bool:
    """Is this worth a login? Bridge or router, and nothing that says otherwise.

    A phone with a built-in switch port reports bridge **and** telephone, and it
    is a phone. Saying so costs one login per phone in an estate that has
    thousands of them, which is what 0007 is about.
    """
    said = _capabilities(capabilities)
    return bool(said & GEAR_CAPABILITIES) and not (said & ENDPOINT_CAPABILITIES)


def is_endpoint(capabilities: str) -> bool:
    """Did it call itself a phone, a station or an access point?

    An empty answer is not a yes. LLDP capabilities are optional and plenty of
    switches send none: "no idea" keeps its node, because throwing away a
    device nobody can describe is how a map loses a switch (0005).
    """
    return bool(_capabilities(capabilities) & ENDPOINT_CAPABILITIES)


__all__ = [
    "CAPABILITY_LETTERS",
    "CAPABILITY_WORDS",
    "ENDPOINT_CAPABILITIES",
    "GEAR_CAPABILITIES",
    "Reported",
    "absorb_link",
    "claim_id",
    "is_endpoint",
    "is_network_gear",
    "order",
]
