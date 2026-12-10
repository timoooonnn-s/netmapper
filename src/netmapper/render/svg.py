"""One layer, one SVG file, zero script (0019) - and the shared drawing code.

This is the output for the case the HTML cannot cover: printing, pasting into a
document, and the notebook whose policy will not run local JavaScript in a file
that arrived from a share. Without script there is nothing to toggle, so there
is one file per layer rather than one file with four.

It is also where the picture itself is drawn. `html` builds its SVG from the
same pieces - `group_frame`, `link_line`, `node_rect`, `node_text` - and differs
only in emitting all four layers' text at once and showing one. Two renderers
that draw the same plan differently would be a bug nobody notices until the
printed copy and the screen disagree, so there is one implementation.
"""

from __future__ import annotations

from collections.abc import Iterator
from xml.sax.saxutils import escape

from ..layers import (
    Layer,
    device_colour,
    guessed_role,
    link_label,
    link_style,
    node_lines,
    speed_word,
)
from ..layout import Box, Geometry, GroupBox, link_ends
from ..model import Device, Link, Plan, Status

FONT = "font-family:'Segoe UI',system-ui,-apple-system,'Helvetica Neue',Arial,sans-serif"
LINE_HEIGHT = 13
LABEL_AT = 0.38  # how far along a link its label sits
TITLE_HEIGHT = 46
LEGEND_HEIGHT = 34


def render(plan: Plan, geometry: Geometry, layer: Layer, *, title: str = "") -> str:
    """One self-contained SVG of one layer. No script, no external reference."""
    height = geometry.height + TITLE_HEIGHT + LEGEND_HEIGHT
    body = "\n".join(
        [
            *_heading(plan, layer, title, geometry.width),
            f'  <g transform="translate(0,{TITLE_HEIGHT})">',
            *(f"  {piece}" for piece in shapes(plan, geometry, layer)),
            "  </g>",
            *_legend(plan, geometry.width, height),
        ]
    )
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {geometry.width:.0f} {height:.0f}" '
        f'width="{geometry.width:.0f}" height="{height:.0f}">\n'
        f'  <rect width="100%" height="100%" fill="#ffffff"/>\n'
        f"{body}\n"
        f"</svg>\n"
    )


def shapes(plan: Plan, geometry: Geometry, layer: Layer) -> Iterator[str]:
    """Group frames, then links, then nodes - in that order, so boxes sit on top."""
    for frame in geometry.groups:
        yield from group_frame(frame)
    ends = link_ends(geometry, plan.links)
    for link in geometry.drawable(plan.links):
        start, end = ends[id(link)]
        yield link_line(link, start=start, end=end)
        yield from link_text(layer, link, start, end)
    for device_id in sorted(geometry.boxes):
        device = plan.device(device_id)
        if device is None:  # pragma: no cover - geometry comes from the same plan
            continue
        box = geometry.boxes[device_id]
        yield node_rect(device, box)
        yield from node_text(node_lines(layer, device), box)


# -------------------------------------------------------------- shared pieces


def group_frame(frame: GroupBox) -> Iterator[str]:
    yield (
        f'<rect class="group" x="{frame.x:.0f}" y="{frame.y:.0f}" width="{frame.width:.0f}" '
        f'height="{frame.height:.0f}" rx="6" fill="#fafafa" stroke="#d0d4d9" '
        f'stroke-dasharray="5 4"/>'
    )
    yield (
        f'<text x="{frame.x + 10:.0f}" y="{frame.y + 19:.0f}" style="{FONT};font-size:12px" '
        f'fill="#5f6368">{escape(frame.group.label)}</text>'
    )


def link_line(
    link: Link, *, start: tuple[float, float] | None = None, end: tuple[float, float] | None = None
) -> str:
    """One link. The coordinates are the two box centres; the style says why it
    is on the picture (`layers.link_style`): dashed means hint, not fact.
    """
    colour, dashed = link_style(link)
    width = 2.4 if link.bundle_id is not None else 1.4
    dash = ' stroke-dasharray="4 4"' if dashed else ""
    points = ""
    if start is not None and end is not None:
        points = f' x1="{start[0]:.0f}" y1="{start[1]:.0f}" x2="{end[0]:.0f}" y2="{end[1]:.0f}"'
    return f'<line class="edge"{points} stroke="{colour}" stroke-width="{width}"{dash}/>'


def link_text(
    layer: Layer,
    link: Link,
    start: tuple[float, float],
    end: tuple[float, float],
    *,
    css_class: str = "",
) -> Iterator[str]:
    label = _edge_label(layer, link)
    if not label:
        return
    # Nearer the `a` end than the middle: two links that cross do so in the
    # middle, and two labels in one place is one label nobody can read.
    middle = (
        start[0] + (end[0] - start[0]) * LABEL_AT,
        start[1] + (end[1] - start[1]) * LABEL_AT,
    )
    classes = f' class="{css_class}"' if css_class else ""
    yield (
        f'<text{classes} x="{middle[0]:.0f}" y="{middle[1] - 3:.0f}" text-anchor="middle" '
        f'style="{FONT};font-size:10px" fill="#3c4043" '
        f'paint-order="stroke" stroke="#ffffff" stroke-width="3" stroke-linejoin="round">'
        f"{escape(label)}</text>"
    )


def node_rect(device: Device, box: Box) -> str:
    dash = ' stroke-dasharray="6 3"' if device.status is not Status.READ else ""
    return (
        f'<rect class="node" x="{box.x:.0f}" y="{box.y:.0f}" width="{box.width:.0f}" '
        f'height="{box.height:.0f}" rx="6" fill="{device_colour(device)}" '
        f'stroke="#ffffff" stroke-width="1.5"{dash}/>'
    )


def node_text(lines: list[str], box: Box, *, css_class: str = "") -> Iterator[str]:
    """The box's lines, centred as a block. First line bold, the rest smaller."""
    centre_x = box.x + box.width / 2
    start = box.y + box.height / 2 - (len(lines) - 1) * LINE_HEIGHT / 2 + 4
    classes = f' class="{css_class}"' if css_class else ""
    for index, line in enumerate(lines):
        weight = "600" if index == 0 else "400"
        size = 11.5 if index == 0 else 10
        yield (
            f'<text{classes} x="{centre_x:.0f}" y="{start + index * LINE_HEIGHT:.0f}" '
            f'text-anchor="middle" style="{FONT};font-size:{size}px;font-weight:{weight}" '
            f'fill="#ffffff">{escape(line)}</text>'
        )


def legend_words(plan: Plan) -> list[str]:
    parts = [
        "solid line: IS-IS, LLDP or vIST",
        "dashed line: a hint, not a fact",
        "dashed box: never logged in to",
    ]
    if any(guessed_role(device) for device in plan.devices.values()):
        parts.append("role with a ?: from its host name, not from the box")
    if plan.findings:
        criticals = sum(1 for finding in plan.findings if finding.severity == "critical")
        parts.append(f"{len(plan.findings)} findings, {criticals} critical")
    return parts


# --------------------------------------------------------------------- inside


def _edge_label(layer: Layer, link: Link) -> str:
    label = link_label(layer, link)
    speed = speed_word(link.speed_mbps) if layer.key == "physical" else ""
    return f"{label} {speed}".strip()


def _heading(plan: Plan, layer: Layer, title: str, width: float) -> list[str]:
    heading = f"{title or 'network plan'} - {layer.title}"
    sub = f"{plan.run.run_id}   {len(plan.devices)} devices   {len(plan.links)} links"
    if plan.run.anonymized:
        sub += "   anonymised"
    return [
        f'  <text x="20" y="26" style="{FONT};font-size:16px;font-weight:600" fill="#202124">'
        f"{escape(heading)}</text>",
        f'  <text x="{width - 20:.0f}" y="26" text-anchor="end" style="{FONT};font-size:11px" '
        f'fill="#5f6368">{escape(sub)}</text>',
    ]


def _legend(plan: Plan, width: float, height: float) -> list[str]:
    """What the colours and the dashes mean, on the picture rather than beside it."""
    y = height - 12
    return [
        f'  <text x="20" y="{y:.0f}" style="{FONT};font-size:10px" fill="#5f6368">'
        f"{escape('   '.join(legend_words(plan)))}</text>",
        f'  <text x="{width - 20:.0f}" y="{y:.0f}" text-anchor="end" '
        f'style="{FONT};font-size:10px" fill="#5f6368">netmapper</text>',
    ]
