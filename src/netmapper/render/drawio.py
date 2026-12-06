"""The editable artifact: plain, uncompressed draw.io XML (0019).

This is the file somebody opens to *change* the plan - move a box, add a note,
drop in the thing netmapper could not see. So two properties matter more than
how pretty it is.

*Plain XML.* draw.io's own default is a deflated, base64'd blob inside the
`<diagram>` element. That is still a `.drawio` file and it still opens, but it
cannot be diffed, searched or fixed by hand. Uncompressed costs file size and
buys all three.

*Stable element ids.* A node's id is its device id and an edge's id is built from
the two ends and their ports, so regenerating a plan produces a file that diffs
against the last one instead of replacing it. That is what makes "the editable
one is the drawio" workable: you can see what changed before you re-apply your
annotations.

The four layers of 0015 are four pages in one file, because draw.io has pages and
they keep the same geometry - which is the one thing 0015 insists on. The
geometry comes from `layout`, so the drawio, the HTML and the SVG are the same
picture.
"""

from __future__ import annotations

import re
from xml.sax.saxutils import escape, quoteattr

from ..layers import LAYERS, Layer, device_colour, link_label, link_style, node_lines
from ..layout import Geometry, GroupBox, link_ends
from ..model import Link, Plan, Status

HOST = "netmapper"
UNSAFE_ID = re.compile(r"[^A-Za-z0-9._-]+")

GROUP_STYLE = (
    "rounded=0;whiteSpace=wrap;html=1;fillColor=none;strokeColor=#9aa0a6;dashed=1;"
    "verticalAlign=top;align=left;spacingLeft=8;spacingTop=4;fontSize=12;fontColor=#5f6368;"
    "container=0;"
)
NODE_STYLE = (
    "rounded=1;whiteSpace=wrap;html=1;fillColor={fill};strokeColor=#ffffff;fontColor=#ffffff;"
    "fontSize=11;align=center;verticalAlign=middle;arcSize=12;{extra}"
)
UNREAD_EXTRA = "dashed=1;dashPattern=6 3;"
EDGE_STYLE = (
    "endArrow=none;html=1;rounded=0;strokeColor={colour};strokeWidth={width};"
    "fontSize=10;fontColor=#3c4043;labelBackgroundColor=#ffffff;{extra}"
)
DASHED_EXTRA = "dashed=1;dashPattern=4 4;"


def render(plan: Plan, geometry: Geometry, *, title: str = "") -> str:
    """The whole file: one page per layer, same geometry on each."""
    pages = "\n".join(_page(plan, geometry, layer) for layer in LAYERS)
    return (
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<mxfile host={quoteattr(HOST)} type="device" '
        f"modified={quoteattr(plan.run.run_id)} agent={quoteattr(_agent(plan, title))}>\n"
        f"{pages}\n"
        f"</mxfile>\n"
    )


def _agent(plan: Plan, title: str) -> str:
    """What produced this page. No user name, host name or path (0019)."""
    return f"netmapper {plan.run.tool_version or ''} {title}".strip()


def _page(plan: Plan, geometry: Geometry, layer: Layer) -> str:
    ends = link_ends(geometry, plan.links)
    cells = [
        '        <mxCell id="0" />',
        '        <mxCell id="1" parent="0" />',
        *(_group_cell(frame) for frame in geometry.groups),
        *(_node_cell(plan, geometry, layer, device_id) for device_id in sorted(geometry.boxes)),
        *(_edge_cell(layer, link, ends.get(id(link))) for link in geometry.drawable(plan.links)),
    ]
    body = "\n".join(cell for cell in cells if cell)
    return (
        f"  <diagram id={quoteattr(layer.key)} name={quoteattr(layer.title)}>\n"
        f'    <mxGraphModel dx="{int(geometry.width)}" dy="{int(geometry.height)}" '
        f'grid="1" gridSize="10" guides="1" tooltips="1" connect="1" arrows="1" fold="1" '
        f'page="1" pageScale="1" pageWidth="{int(geometry.width)}" '
        f'pageHeight="{int(geometry.height)}" math="0" shadow="0">\n'
        f"      <root>\n{body}\n      </root>\n"
        f"    </mxGraphModel>\n"
        f"  </diagram>"
    )


def _group_cell(frame: GroupBox) -> str:
    label = frame.group.label
    return (
        f"        <mxCell id={quoteattr(_ident('group', label))} value={quoteattr(label)} "
        f'style={quoteattr(GROUP_STYLE)} vertex="1" parent="1">\n'
        f'          <mxGeometry x="{_round(frame.x)}" y="{_round(frame.y)}" '
        f'width="{_round(frame.width)}" height="{_round(frame.height)}" as="geometry" />\n'
        f"        </mxCell>"
    )


def _node_cell(plan: Plan, geometry: Geometry, layer: Layer, device_id: str) -> str:
    device = plan.device(device_id)
    box = geometry.boxes[device_id]
    if device is None:  # pragma: no cover - geometry is built from the same plan
        return ""
    value = "<br/>".join(escape(line) for line in node_lines(layer, device))
    style = NODE_STYLE.format(
        fill=device_colour(device),
        extra="" if device.status is Status.READ else UNREAD_EXTRA,
    )
    return (
        f"        <mxCell id={quoteattr(_ident('node', device_id))} value={quoteattr(value)} "
        f'style={quoteattr(style)} vertex="1" parent="1">\n'
        f'          <mxGeometry x="{_round(box.x)}" y="{_round(box.y)}" '
        f'width="{_round(box.width)}" height="{_round(box.height)}" as="geometry" />\n'
        f"        </mxCell>"
    )


def _edge_cell(
    layer: Layer,
    link: Link,
    ends: tuple[tuple[float, float], tuple[float, float]] | None = None,
) -> str:
    colour, dashed = link_style(link)
    style = EDGE_STYLE.format(
        colour=colour,
        width=2 if link.bundle_id is not None else 1,
        extra=DASHED_EXTRA if dashed else "",
    )
    label = link_label(layer, link)
    return (
        f"        <mxCell id={quoteattr(edge_id(link))} value={quoteattr(escape(label))} "
        f'style={quoteattr(style)} edge="1" parent="1" '
        f"source={quoteattr(_ident('node', link.a))} "
        f"target={quoteattr(_ident('node', link.b))}>\n"
        f'          <mxGeometry relative="1" as="geometry">{_waypoint(ends)}</mxGeometry>\n'
        f"        </mxCell>"
    )


def _waypoint(ends: tuple[tuple[float, float], tuple[float, float]] | None) -> str:
    """One point in the middle, so parallel links do not land on one line.

    draw.io routes an edge itself, and two edges between the same pair of boxes
    get the same route. A waypoint at the midpoint `layout` fanned out to is the
    smallest thing that keeps a two-member MLT looking like two cables.
    """
    if ends is None:
        return ""
    (x1, y1), (x2, y2) = ends
    return (
        f'\n            <Array as="points">'
        f'<mxPoint x="{(x1 + x2) / 2:.0f}" y="{(y1 + y2) / 2:.0f}" /></Array>\n          '
    )


def edge_id(link: Link) -> str:
    """Stable across runs: the two ends and the ports, nothing positional."""
    return _ident("edge", f"{link.a}~{link.a_port}~{link.b}~{link.b_port}")


def _ident(prefix: str, raw: str) -> str:
    cleaned = UNSAFE_ID.sub("-", raw).strip("-") or "x"
    return f"{prefix}-{cleaned}"


def _round(value: float) -> str:
    return f"{value:.0f}"
