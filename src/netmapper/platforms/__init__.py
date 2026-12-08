"""The platforms netmapper can read, and how one is chosen.

The order is the order they are tried in, and it is also the order of decisions
0011 and 0031: Fabric Engine is the flagship and the family we are sure of, BOSS
comes next on real captures, Junos last and doc-derived, and anything
unrecognised is a marked node rather than a failure (0005).

The order matters for `identify`, because the three recognise themselves in
different words of the same kind of text and only the first match is taken. They
do not overlap - `voss`/`vsp`/`fabric engine`, `ethernet routing switch`,
`junos`/`juniper` - and keeping Fabric Engine first means the platform this
estate is made of is also the one decided first.
"""

from __future__ import annotations

from ..model import Device
from .base import Claim, Collected, FabricMember, Platform, Runner, collect_steps
from .boss import Boss
from .fabric_engine import FabricEngine
from .junos import Junos

PLATFORMS: tuple[Platform, ...] = (FabricEngine(), Boss(), Junos())


def by_key(key: str) -> Platform | None:
    return next((platform for platform in PLATFORMS if platform.key == key), None)


def identify(banner: str) -> Platform | None:
    """The platform that recognises itself in what a device said about itself.

    One piece of text, against all three. That text can be a probe's reply or a
    neighbour's LLDP system description, and `collect` uses it for both: the
    description decides which profile to dial, and the probes decide what the
    box actually is (0032). Each platform carries the probe its own family
    answers, because `show sys-info` is not a Junos command.
    """
    return next((platform for platform in PLATFORMS if platform.identifies(banner)), None)


__all__ = [
    "PLATFORMS",
    "Boss",
    "Claim",
    "Collected",
    "Device",
    "FabricEngine",
    "FabricMember",
    "Junos",
    "Platform",
    "Runner",
    "by_key",
    "collect_steps",
    "identify",
]
