"""The platforms netmapper can read, and how one is chosen.

The order is the order they are tried in, and it is also the order of decision
0011: Fabric Engine is the flagship, everything else is secondary, and anything
unrecognised is a marked node rather than a failure (0005).
"""

from __future__ import annotations

from ..model import Device
from .base import Claim, Collected, FabricMember, Platform, Runner, collect_steps
from .fabric_engine import FabricEngine

PLATFORMS: tuple[Platform, ...] = (FabricEngine(),)


def by_key(key: str) -> Platform | None:
    return next((platform for platform in PLATFORMS if platform.key == key), None)


def identify(banner: str) -> Platform | None:
    """The platform that recognises itself in a `show sys-info` reply, if any."""
    return next((platform for platform in PLATFORMS if platform.identifies(banner)), None)


__all__ = [
    "PLATFORMS",
    "Claim",
    "Collected",
    "Device",
    "FabricEngine",
    "FabricMember",
    "Platform",
    "Runner",
    "by_key",
    "collect_steps",
    "identify",
]
