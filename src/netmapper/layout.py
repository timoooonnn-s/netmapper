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
   somebody else and have no role yet. The network's own hierarchy, drawn as
   the page's hierarchy - a device we could not read keeps its place in it.
3. **Boxes inside a tier** - vIST partners next to each other, then by name.

Nothing random, nothing iterative, no dependence on dictionary order. The same
plan renders to the same pixels, which is what lets two plans be diffed and what
keeps a printed copy comparable to the one on screen.

All three renderers take their coordinates from here, so the HTML, the `.drawio`
and the SVG are the same picture.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from math import ceil, sqrt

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
TIER_ORDER: tuple[Role, ...] = (
    Role.BCB,
    Role.BEB,
    Role.ROUTER,
    Role.FIREWALL,
    Role.LOADBALANCER,
    Role.ACCESS,
    Role.UNKNOWN,
)

# How many boxes a drawn row holds before the tier wraps onto another row, and
# the page shape the groups are arranged towards (4:3 is close enough to a
# screen and to a sheet of paper that both are legible).
TIER_WRAP = 6
TARGET_ASPECT = 1.4
MAX_COLUMNS = 6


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
    """Which row inside its group: the device's role, whoever managed to read it.

    Status deliberately does not decide this. A dead core is still a core, and
    an estate run has a few: drawing them in a row of their own at the bottom
    puts a BCB underneath the access switches that hang off it, and splits a
    vIST pair across the group when only one half answered. The box is already
    drawn dashed - position is for the topology (0015), colour and outline are
    for what we could read (0005).

    What does land in the extra bottom row is a device with no role at all:
    something another switch mentioned and nobody has ever logged in to.
    """
    if device.role is Role.UNKNOWN and device.status is not Status.READ:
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


def _wrap_at(count: int) -> int:
    """How many boxes per row for a tier of `count` of them.

    Six is right for the handful of cores in a site. An access tier with two
    hundred switches in it wrapped at six is a column thirty rows deep, which
    is a page nobody can read and a canvas nothing fits on, so a big tier wraps
    towards a rectangle instead (0038).
    """
    if count <= TIER_WRAP:
        return TIER_WRAP
    return max(TIER_WRAP, ceil(sqrt(count * TARGET_ASPECT)))


def _tiers(devices: list[Device]) -> list[list[Device]]:
    """The group's devices as drawn rows, top to bottom.

    One tier is one level of the network's hierarchy, but at estate scale a tier
    is not one row: a site with thirty access switches laid in a single line is
    five thousand pixels of group nobody can read. A wide tier is wrapped into
    several rows, which keeps a group close to square and the page close to a
    shape that fits on a screen (0012).
    """
    by_tier: dict[int, list[Device]] = {}
    for device in devices:
        by_tier.setdefault(_tier_of(device), []).append(device)

    rows: list[list[Device]] = []
    for index in sorted(by_tier):
        rows.extend(_wrap(sorted(by_tier[index], key=_order_key)))
    return rows


def _wrap(tier: list[Device]) -> list[list[Device]]:
    """One tier as rows, wrapped to a readable rectangle, keeping vIST pairs whole.

    The pair is the one adjacency the order exists to produce (`_order_key`), so
    a row break that lands between two partners is moved by one box rather than
    putting an SMLT pair on two lines.
    """
    rows: list[list[Device]] = []
    rest = tier
    width = _wrap_at(len(tier))
    while rest:
        take = min(width, len(rest))
        if 1 < take < len(rest) and _pairing(rest[take - 1]) == _pairing(rest[take]):
            take -= 1
        rows.append(rest[:take])
        rest = rest[take:]
    return rows or [[]]


def _pairing(device: Device) -> str:
    return min(device.id, device.vist_peer) if device.vist_peer else ""


def _group_size(rows: list[list[Device]]) -> tuple[float, float]:
    widest = max((len(row) for row in rows), default=1)
    width = widest * NODE_WIDTH + max(0, widest - 1) * GAP_X + 2 * GROUP_PADDING
    height = (
        GROUP_HEADER + len(rows) * NODE_HEIGHT + max(0, len(rows) - 1) * GAP_Y + 2 * GROUP_PADDING
    )
    return (width, height)


def _columns(sizes: list[tuple[float, float]]) -> int:
    """How many groups per row: whichever count comes closest to a page shape.

    Groups differ wildly in size - a two-switch site and a forty-switch campus
    are both one group - so a fixed table of counts produces a canvas six times
    wider than it is tall, which prints on nothing and reads on no screen. This
    tries each count and keeps the one whose canvas is nearest `TARGET_ASPECT`,
    the fewest columns winning a tie, because fewer columns means fewer groups
    side by side and shorter lines between them.
    """
    if len(sizes) <= 1:
        return 1
    best, best_miss = 1, None
    for columns in range(1, min(len(sizes), MAX_COLUMNS) + 1):
        width, height = _canvas(sizes, columns)
        miss = abs((width / height if height else 0) - TARGET_ASPECT)
        if best_miss is None or miss < best_miss:
            best, best_miss = columns, miss
    return best


def _canvas(sizes: list[tuple[float, float]], columns: int) -> tuple[float, float]:
    """How big the page would be with `columns` groups per row."""
    widths = [0.0] * columns
    heights: list[float] = []
    for index, (width, height) in enumerate(sizes):
        column = index % columns
        widths[column] = max(widths[column], width)
        if column == 0:
            heights.append(height)
        else:
            heights[-1] = max(heights[-1], height)
    return (
        MARGIN + sum(widths) + (columns - 1) * GROUP_GAP + MARGIN,
        MARGIN + sum(heights) + (len(heights) - 1) * GROUP_GAP + MARGIN,
    )


def arrange(devices: dict[str, Device], placement: Placement) -> Geometry:
    """Place every device in `placement`'s groups. Deterministic for a given plan."""
    laid_out: list[tuple[Group, list[list[Device]], tuple[float, float]]] = []
    for group in placement.groups:
        members = [devices[device_id] for device_id in group.members if device_id in devices]
        if not members:
            continue
        rows = _tiers(members)
        laid_out.append((group, rows, _group_size(rows)))

    if not laid_out:
        return Geometry(width=2 * MARGIN, height=2 * MARGIN)

    columns = _columns([size for _, _, size in laid_out])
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
Point = tuple[float, float]


def link_ends(
    geometry: Geometry, links: list[Link]
) -> dict[int, tuple[tuple[float, float], tuple[float, float]]]:
    """Where each link is drawn, keyed by `id(link)`, parallel ones fanned out.

    A bundle is drawn as a bundle: an MLT of eight is eight lines, spread along
    the border of each box it leaves, the way a cable bundle is drawn by hand
    rather than as eight lines converging on one point. All three renderers use
    this, so the fan is the same fan in the HTML, the SVG and the drawio.

    The spread happens **after** the border is found and is clamped to the box.
    It used to happen before, by sliding the whole segment sideways and then
    asking `_edge` where it crossed - but `_edge` measures from a box's centre,
    and an offset start is not the centre, so the answer was wrong by the whole
    offset. On a plan with 2-member bundles that is invisible. On a real one
    with 8-member MLTs the fan is wider than a box is tall, and most of the
    lines end in open space near a device rather than on it: 6196 of 7834 ends
    on a 490-device plan (0042).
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
            box_a, box_b = geometry.boxes[link.a], geometry.boxes[link.b]
            step = _fan_step(len(parallel), box_a, box_b, start, end)
            offset = (index - (len(parallel) - 1) / 2) * step
            placed[id(link)] = (
                _spread(box_a, _edge(box_a, start, end), start, end, offset),
                _spread(box_b, _edge(box_b, end, start), end, start, offset),
            )
    return placed


def _fan_step(count: int, box_a: Box, box_b: Box, start: Point, end: Point) -> float:
    """How far apart to draw the lines of one bundle, so the fan fits the box.

    `LINK_SPACING` where there is room, less where there is not. The limit is
    the smaller box's extent across the link: a bundle spread wider than that
    has lines leaving from beside a device instead of from it.
    """
    if count < 2:
        return 0.0
    dx, dy = end[0] - start[0], end[1] - start[1]
    # Across a mostly-horizontal link the room is the box's height, and the
    # other way round. Four fifths of it, so a fan never reaches the corners.
    across = (
        min(box_a.height, box_b.height) if abs(dx) >= abs(dy) else min(box_a.width, box_b.width)
    )
    return min(LINK_SPACING, across * 0.8 / (count - 1))


def _spread(box: Box, at: Point, inside: Point, towards: Point, offset: float) -> Point:
    """Slide one end along the box's border, and keep it on the box."""
    if not offset:
        return at
    dx, dy = towards[0] - inside[0], towards[1] - inside[1]
    length = (dx * dx + dy * dy) ** 0.5 or 1.0
    moved = (at[0] - dy / length * offset, at[1] + dx / length * offset)
    return (
        min(max(moved[0], box.x), box.x + box.width),
        min(max(moved[1], box.y), box.y + box.height),
    )


def _edge(
    box: Box, inside: tuple[float, float], towards: tuple[float, float]
) -> tuple[float, float]:
    """Move a line's end from a box's middle out to the box's border.

    Boxes are painted over the links, so a line drawn centre to centre and
    passing behind three other boxes on its way looks like three lines that
    start nowhere. Ending at the border means every line visibly leaves a box
    and arrives at one, which is the difference between a diagram and a scribble
    on a page with six hundred links on it (0038).
    """
    dx, dy = towards[0] - inside[0], towards[1] - inside[1]
    if not dx and not dy:  # pragma: no cover - two boxes cannot share a centre
        return inside
    half_width, half_height = box.width / 2, box.height / 2
    # How far along the segment the border is, on whichever axis it crosses first.
    steps = [abs(half_width / dx) if dx else None, abs(half_height / dy) if dy else None]
    step = min(value for value in steps if value is not None)
    return (inside[0] + dx * min(step, 1.0), inside[1] + dy * min(step, 1.0))
