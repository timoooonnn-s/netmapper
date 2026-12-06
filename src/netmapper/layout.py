"""Where every box goes.

There is no force-directed anything here. The plan is not editable in the HTML
and carries no saved positions (decision 0019), so the generated geometry has to
be good enough to keep *and* identical run to run. Both come from the same
choice: place by what the device **is**, not by solving for its links.

Three nested arrangements, each fully ordered:

1. **Groups** - one box per site, or per site and SPB area - placed left to
   right, top to bottom, in sorted key order.
2. **Tiers inside a group** - backbone core at the top, then backbone edge,
   routers, access switches, and last the devices that were only ever seen by
   somebody else. The network's own hierarchy, drawn as the page's hierarchy.
3. **Boxes inside a tier** - vIST partners next to each other, then by name.

Nothing random, nothing iterative, no dependence on dictionary order. The same
plan renders to the same pixels, which is what lets two plans be diffed and what
keeps a printed copy comparable to the one on screen.

All three renderers take their coordinates from here, so the HTML, the `.drawio`
and the SVG are the same picture.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Device, Link, Role, Status
from .site import Group, Placement

NODE_WIDTH = 170
NODE_HEIGHT = 54
GAP_X = 34
GAP_Y = 86
GROUP_PADDING = 30
GROUP_HEADER = 30
GROUP_GAP = 60
MARGIN = 40

# Top to bottom. The order is the network's hierarchy, so the page reads the way
# an engineer draws it on a whiteboard: core at the top, edge below it.
TIER_ORDER: tuple[Role, ...] = (Role.BCB, Role.BEB, Role.ROUTER, Role.ACCESS, Role.UNKNOWN)


@dataclass(frozen=True)
class Box:
    """A placed device."""

    device_id: str
    x: float
    y: float
    width: float = NODE_WIDTH
    height: float = NODE_HEIGHT

    @property
    def centre(self) -> tuple[float, float]:
        return (self.x + self.width / 2, self.y + self.height / 2)


@dataclass(frozen=True)
class GroupBox:
    """A placed group, with its own frame drawn around its devices."""

    group: Group
    x: float
    y: float
    width: float
    height: float


@dataclass
class Geometry:
    """The whole drawn page: every box, every frame, and how big the canvas is."""

    boxes: dict[str, Box] = field(default_factory=dict)
    groups: tuple[GroupBox, ...] = ()
    width: float = 0
    height: float = 0

    def centre_of(self, device_id: str) -> tuple[float, float] | None:
        box = self.boxes.get(device_id)
        return box.centre if box else None

    def drawable(self, links: list[Link]) -> list[Link]:
        """Links with both ends placed. A link to a device off this page is not drawn."""
        return [link for link in links if link.a in self.boxes and link.b in self.boxes]


def _tier_of(device: Device) -> int:
    """Which row inside its group. A device nobody logged into sits at the bottom."""
    if device.status is not Status.READ:
        return len(TIER_ORDER)
    try:
        return TIER_ORDER.index(device.role)
    except ValueError:
        return TIER_ORDER.index(Role.UNKNOWN)


def _order_key(device: Device) -> tuple[str, str]:
    """Sort inside a tier: vIST partners adjacent, then by name.

    Both halves of a pair get the same first element - the lower of the two ids -
    so they sort next to each other however they are named, which is how the two
    boxes of an SMLT pair end up side by side.
    """
    pair = min(device.id, device.vist_peer) if device.vist_peer else device.id
    return (pair, device.label.lower())


def _tiers(devices: list[Device]) -> list[list[Device]]:
    rows: dict[int, list[Device]] = {}
    for device in devices:
        rows.setdefault(_tier_of(device), []).append(device)
    return [sorted(rows[index], key=_order_key) for index in sorted(rows)]


def _group_size(tiers: list[list[Device]]) -> tuple[float, float]:
    widest = max((len(tier) for tier in tiers), default=1)
    width = widest * NODE_WIDTH + max(0, widest - 1) * GAP_X + 2 * GROUP_PADDING
    height = (
        GROUP_HEADER + len(tiers) * NODE_HEIGHT + max(0, len(tiers) - 1) * GAP_Y + 2 * GROUP_PADDING
    )
    return (width, height)


def _columns(count: int) -> int:
    """How many groups per row. Wide enough to use the page, not so wide it scrolls."""
    if count <= 1:
        return 1
    if count <= 4:
        return 2
    if count <= 9:
        return 3
    return 4


def arrange(devices: dict[str, Device], placement: Placement) -> Geometry:
    """Place every device in `placement`'s groups. Deterministic for a given plan."""
    laid_out: list[tuple[Group, list[list[Device]], tuple[float, float]]] = []
    for group in placement.groups:
        members = [devices[device_id] for device_id in group.members if device_id in devices]
        if not members:
            continue
        tiers = _tiers(members)
        laid_out.append((group, tiers, _group_size(tiers)))

    if not laid_out:
        return Geometry(width=2 * MARGIN, height=2 * MARGIN)

    columns = _columns(len(laid_out))
    row_heights: list[float] = []
    column_widths = [0.0] * columns
    for index, (_, _rows, (width, height)) in enumerate(laid_out):
        column = index % columns
        column_widths[column] = max(column_widths[column], width)
        if column == 0:
            row_heights.append(height)
        else:
            row_heights[-1] = max(row_heights[-1], height)

    geometry = Geometry()
    group_boxes: list[GroupBox] = []
    for index, (group, tiers, (width, height)) in enumerate(laid_out):
        column, row = index % columns, index // columns
        origin_x = MARGIN + sum(column_widths[:column]) + column * GROUP_GAP
        origin_y = MARGIN + sum(row_heights[:row]) + row * GROUP_GAP
        group_boxes.append(
            GroupBox(group=group, x=origin_x, y=origin_y, width=width, height=height)
        )

        for tier_index, tier in enumerate(tiers):
            tier_width = len(tier) * NODE_WIDTH + max(0, len(tier) - 1) * GAP_X
            start_x = origin_x + (width - tier_width) / 2
            y = origin_y + GROUP_HEADER + GROUP_PADDING + tier_index * (NODE_HEIGHT + GAP_Y)
            for position, device in enumerate(tier):
                x = start_x + position * (NODE_WIDTH + GAP_X)
                geometry.boxes[device.id] = Box(device_id=device.id, x=x, y=y)

    geometry.groups = tuple(group_boxes)
    geometry.width = MARGIN + sum(column_widths) + (columns - 1) * GROUP_GAP + MARGIN
    geometry.height = MARGIN + sum(row_heights) + (len(row_heights) - 1) * GROUP_GAP + MARGIN
    return geometry


# How far apart parallel links are drawn. An MLT is two or three cables between
# the same pair of boxes, and three lines on top of each other is one line with
# three labels fighting over it - which is exactly the thing (a bundle) that a
# physical plan has to show clearly.
LINK_SPACING = 15.0


def link_ends(
    geometry: Geometry, links: list[Link]
) -> dict[int, tuple[tuple[float, float], tuple[float, float]]]:
    """Where each link is drawn, keyed by `id(link)`, parallel ones fanned out.

    Both ends of a link move by the same perpendicular offset, so the lines stay
    parallel - the way a cable bundle is drawn by hand - rather than converging
    on one point at each box. All three renderers use this, so the fan is the
    same fan in the HTML, the SVG and the drawio.
    """
    grouped: dict[frozenset[str], list[Link]] = {}
    for link in geometry.drawable(links):
        grouped.setdefault(link.ends(), []).append(link)

    placed: dict[int, tuple[tuple[float, float], tuple[float, float]]] = {}
    for parallel in grouped.values():
        for index, link in enumerate(parallel):
            start, end = geometry.centre_of(link.a), geometry.centre_of(link.b)
            if start is None or end is None:  # pragma: no cover - drawable() filtered
                continue
            offset = (index - (len(parallel) - 1) / 2) * LINK_SPACING
            placed[id(link)] = _offset(start, end, offset)
    return placed


def _offset(
    start: tuple[float, float], end: tuple[float, float], distance: float
) -> tuple[tuple[float, float], tuple[float, float]]:
    """The same segment, moved sideways by `distance`."""
    if not distance:
        return (start, end)
    dx, dy = end[0] - start[0], end[1] - start[1]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    shift = (-dy / length * distance, dx / length * distance)
    return (
        (start[0] + shift[0], start[1] + shift[1]),
        (end[0] + shift[0], end[1] + shift[1]),
    )
