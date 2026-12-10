"""Which site a device is at, so a 150-node plan is a dozen labelled groups
rather than 150 circles (decision 0012).

The name carries it. `gx-11-s72-p1` is at `gx-11`, and nobody has to maintain a
second list of which box is where. Two steps, kept apart on purpose:

*resolve* - the site a device belongs to. Configured patterns first, so a plan
is headed "Frankfurt DC1" rather than `gx-11`; then the leading segments of the
name, so a device at a site nobody has configured yet still lands somewhere
sensible instead of in a bucket called "other".

*group* - what shares one drawn group. Site is the outer axis and the SPB area
the inner one, because an area that spans two sites is worth seeing as two
groups and a site with two areas is worth seeing as two groups too.

switch-migrator solves the first half of this for its cabling sheet, in
`switch_migrator/location.py`. This is the same idea; it is small enough to
state twice and the axes differ.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .model import Device, short_name
from .names import Pattern, parse_patterns

UNNAMED = "unplaced"
SEGMENT = re.compile(r"[-_.]")


@dataclass(frozen=True)
class SitePattern:
    """One configured site: a label, and the name patterns that belong to it.

    The patterns are `names.Pattern`, the same dialect as `[roles]` and
    `[dial]` - one file, one way of writing a host name pattern (0034).
    """

    name: str
    patterns: tuple[Pattern, ...] = ()

    @classmethod
    def of(cls, name: str, *patterns: str) -> SitePattern:
        """`SitePattern.of("Lab", "fe-0*")` - for tests and for callers with text."""
        return cls(name=name, patterns=parse_patterns(patterns))

    def matches(self, device_name: str) -> bool:
        return any(pattern.matches(device_name) for pattern in self.patterns)


@dataclass
class SiteRules:
    """How to turn a device name into a site label."""

    patterns: tuple[SitePattern, ...] = ()
    fallback_segments: int = 2

    def resolve(self, device: Device) -> str:
        name = short_name(device.name)
        if not name:
            return UNNAMED
        for pattern in self.patterns:
            if pattern.matches(name):
                return pattern.name
        return self._from_segments(name)

    def _from_segments(self, name: str) -> str:
        """The site prefix of a host name, when the name actually has one.

        A name has to have more segments than we take, or there is nothing left
        in it to identify the device and what we took was never a site - it was
        the whole name. `fr-01-s00-a001` is a device at `fr-01`; `unknown-003`
        and `sepa1b2c3` are devices nobody can place.

        This is not a nicety. Every distinct answer here is a drawn group, so a
        name-shaped-like-a-device answer put two hundred boxes in two hundred
        groups of one, spread the canvas to eight thousand pixels, and drew the
        links as a star across it (0038).
        """
        segments = [s for s in SEGMENT.split(name) if s]
        take = max(1, self.fallback_segments)
        if len(segments) <= take:
            return UNNAMED
        return "-".join(segments[:take])


@dataclass(frozen=True)
class Group:
    """One drawn group: a site, optionally narrowed to one SPB area."""

    site: str
    area: str = ""
    members: tuple[str, ...] = ()  # device ids, sorted

    @property
    def key(self) -> tuple[str, str]:
        return (self.site, self.area)

    @property
    def label(self) -> str:
        return f"{self.site} / {self.area}" if self.area else self.site


@dataclass
class Placement:
    """Every device's site, and the groups the plan draws."""

    site_of: dict[str, str] = field(default_factory=dict)
    groups: tuple[Group, ...] = ()

    def group_of(self, device_id: str) -> Group | None:
        return next((g for g in self.groups if device_id in g.members), None)

    def sites(self) -> tuple[str, ...]:
        """Site labels, in the order the plan should present them."""
        seen: dict[str, None] = {}
        for group in self.groups:
            seen.setdefault(group.site, None)
        return tuple(seen)


def place(devices: dict[str, Device], rules: SiteRules | None = None) -> Placement:
    """Assign every device a site and bundle them into drawn groups.

    Groups come back sorted, and members within a group sorted, because the
    layout has to be identical run to run (decision 0019).
    """
    rules = rules or SiteRules()
    site_of = {device_id: rules.resolve(device) for device_id, device in devices.items()}

    buckets: dict[tuple[str, str], list[str]] = {}
    for device_id, device in devices.items():
        buckets.setdefault((site_of[device_id], device.area), []).append(device_id)

    groups = tuple(
        Group(site=site, area=area, members=tuple(sorted(members)))
        for (site, area), members in sorted(buckets.items())
    )
    return Placement(site_of=site_of, groups=groups)


def regroup(devices: dict[str, Device]) -> Placement:
    """Group by the site each device already carries, rather than working one out.

    `place` reads a site out of a device's name. This takes the answer that is
    already on the device, which is the only right one for a plan that has been
    through `anonymize`: its names are pseudonyms, its ids are new, and its site
    labels were pseudonymised together so that the grouping survives.
    """
    site_of = {device_id: (device.site or UNNAMED) for device_id, device in devices.items()}
    buckets: dict[tuple[str, str], list[str]] = {}
    for device_id, device in devices.items():
        buckets.setdefault((site_of[device_id], device.area), []).append(device_id)
    groups = tuple(
        Group(site=site, area=area, members=tuple(sorted(members)))
        for (site, area), members in sorted(buckets.items())
    )
    return Placement(site_of=site_of, groups=groups)
