"""The plan you read: one HTML file, complete on its own (0019).

Everything is inlined - the SVG, the styles, the script and the per-device
detail. No CDN, no `fetch`, no sidecar: the file is copied off a share onto a
notebook on its own, and anything it needed next to it would arrive without it.

The four layers of 0015 are in the same picture, not four pictures. Every box
carries all four of its label sets and CSS shows one, so switching layers cannot
move anything - which is the promise 0015 makes and the reason the geometry is
computed once, in `layout`, for all three renderers.

What the script does is small on purpose, because a `.html` from a share is
exactly where a strict policy stops JavaScript: switch layer, filter by name,
show a device's detail, zoom and move about, and drag a box. If none of it runs
the picture is still there, still readable, still the default layer, still
scaled to the pane by CSS alone - and the `.svg` output is the answer for the
notebook where that happens (0019).

Dragging is transient and saved nowhere. That is what keeps this one file, and
why the `.drawio` is the editable artifact.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from xml.sax.saxutils import escape

from ..layers import DEFAULT_LAYER, LAYERS, link_label, node_lines, speed_word
from ..layout import Geometry, link_ends
from ..model import Device, Plan, Port, Status
from ..site import Placement
from . import svg

# How many ports a device's detail panel lists. A 96-port chassis with nothing
# on sixty of them is not detail, it is scrolling; the ones that matter are the
# ones with a link, a name or a problem (`_ports_worth_showing`).
MAX_PORTS = 24


def render(
    plan: Plan,
    geometry: Geometry,
    *,
    title: str = "",
    placement: Placement | None = None,
) -> str:
    """The whole file. Deterministic: same plan in, same bytes out (0019)."""
    data = {
        "run": {
            "id": plan.run.run_id,
            "seed": plan.run.seed,
            "devices": len(plan.devices),
            "links": len(plan.links),
            "anonymized": plan.run.anonymized,
            "counts": plan.run.counts,
        },
        "devices": {device.id: _device_data(plan, device) for device in plan.devices.values()},
        "findings": [
            {
                "rule": finding.rule,
                "severity": finding.severity,
                "title": finding.title,
                "evidence": finding.evidence,
                "advice": finding.advice,
                "devices": list(finding.devices),
            }
            for finding in plan.findings
        ],
        "sites": [group.label for group in (placement.groups if placement else ())],
    }
    heading = title or "network plan"
    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="en">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width,initial-scale=1">',
            f"<title>{escape(heading)} - {escape(plan.run.run_id)}</title>",
            f"<style>{_CSS}</style>",
            "</head>",
            "<body>",
            *_header(plan, heading),
            '<main id="main">',
            f'<div id="canvas">{_svg(plan, geometry)}</div>',
            *_side_panel(plan),
            "</main>",
            f'<script id="plan" type="application/json">{_json(data)}</script>',
            f"<script>{_SCRIPT}</script>",
            "</body>",
            "</html>",
            "",
        ]
    )


# ------------------------------------------------------------------- the page


def _header(plan: Plan, heading: str) -> list[str]:
    # Counted off the devices, not off `run.counts`: the counts are what the
    # run reported about itself, and a plan assembled any other way - merged,
    # anonymised, loaded from a file - would otherwise claim every device was
    # read while the picture below it shows dashed boxes (0005).
    unread = sum(1 for device in plan.devices.values() if device.status is not Status.READ)
    facts = [
        f"{len(plan.devices)} devices",
        f"{len(plan.links)} links",
        f"{unread} not read" if unread else "every device read",
        plan.run.run_id,
    ]
    if plan.run.anonymized:
        facts.append("anonymised")
    buttons = "".join(
        f'<button class="layer" data-layer="{layer.key}" title="{escape(layer.hint)}">'
        f"{escape(layer.title)}</button>"
        for layer in LAYERS
    )
    return [
        "<header>",
        f'<div class="titles"><h1>{escape(heading)}</h1><p>{escape("   ".join(facts))}</p></div>',
        f'<div class="layers">{buttons}</div>',
        *_zoom_controls(),
        '<input id="search" type="search" placeholder="find a device by name, '
        'address or nickname" autocomplete="off">',
        "</header>",
    ]


def _zoom_controls() -> list[str]:
    """Smaller, bigger, back to the whole page.

    A 170-device plan is four thousand pixels wide (0012). Scaled to a pane it
    is a shape, not a plan - the labels are the plan - so the picture has to be
    able to get bigger than the window it is in, and the window has to be able
    to move over it.
    """
    return [
        '<div class="zoombar">',
        '<button class="zoom" id="zoom-out" title="smaller">&minus;</button>',
        '<input id="zoom-level" type="text" inputmode="numeric" size="4" value="fit" '
        'title="type a percentage and press enter" aria-label="zoom percentage">',
        '<button class="zoom" id="zoom-in" title="bigger">+</button>',
        '<button class="zoom" id="zoom-fit" title="the whole plan in the pane">fit</button>',
        '<button class="zoom" id="focus-clear" hidden '
        'title="show the whole plan again (esc)">unfocus</button>',
        "</div>",
    ]


def _side_panel(plan: Plan) -> list[str]:
    criticals = sum(1 for finding in plan.findings if finding.severity == "critical")
    return [
        '<aside id="side">',
        '<section id="detail"><p class="hint">Click a device for its detail. '
        "Double-click one to keep just it and its neighbours - shift and "
        "double-click to add another. Escape, or a double-click on the background, "
        "shows everything again. "
        "Drag a device to move it; that is not saved anywhere, by design. "
        "Drag the background to move about the plan; ctrl and the wheel, or the "
        "buttons above, to zoom - or type a percentage into the box.</p></section>",
        f'<section id="findings"><h2>Findings ({len(plan.findings)}'
        f"{f', {criticals} critical' if criticals else ''})</h2>"
        '<ul id="finding-list"></ul></section>',
        f"<footer>{escape('   '.join(svg.legend_words(plan)))}</footer>",
        "</aside>",
    ]


def _svg(plan: Plan, geometry: Geometry) -> str:
    """One picture, every layer's text in it, the default layer shown."""
    body = "\n".join(_svg_body(plan, geometry))
    return (
        f'<svg id="plan-svg" data-layer="{DEFAULT_LAYER.key}" '
        f'xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {geometry.width:.0f} {geometry.height:.0f}">\n{body}\n</svg>'
    )


def _svg_body(plan: Plan, geometry: Geometry) -> Iterator[str]:
    group_of = {
        device_id: frame.group.label
        for frame in geometry.groups
        for device_id in frame.group.members
    }
    for frame in geometry.groups:
        yield (
            f'<g class="frame" data-group="{escape(frame.group.label)}">'
            + "".join(svg.group_frame(frame))
            + "</g>"
        )

    ends = link_ends(geometry, plan.links)
    for link in geometry.drawable(plan.links):
        start, end = ends[id(link)]
        pieces = [svg.link_line(link, start=start, end=end)]
        for layer in LAYERS:
            pieces.extend(svg.link_text(layer, link, start, end, css_class=f"l l-{layer.key}"))
        yield (
            f'<g class="link" data-a="{escape(link.a)}" data-b="{escape(link.b)}">'
            + "".join(pieces)
            + "</g>"
        )

    for device_id in sorted(geometry.boxes):
        device = plan.device(device_id)
        if device is None:  # pragma: no cover - geometry comes from the same plan
            continue
        box = geometry.boxes[device_id]
        pieces = [svg.node_rect(device, box)]
        for layer in LAYERS:
            pieces.extend(
                svg.node_text(node_lines(layer, device), box, css_class=f"l l-{layer.key}")
            )
        yield (
            f'<g class="device" data-id="{escape(device_id)}" '
            f'data-group="{escape(group_of.get(device_id, ""))}" '
            f'data-find="{escape(_searchable(device))}" tabindex="0">' + "".join(pieces) + "</g>"
        )


def _searchable(device: Device) -> str:
    parts = [device.label, device.id, device.nickname, device.model, device.site, *device.addresses]
    return " ".join(part for part in parts if part).lower()


# ------------------------------------------------------------------ the detail


def _device_data(plan: Plan, device: Device) -> dict[str, Any]:
    """What the panel shows for one device. Flat, so the script stays small."""
    return {
        "label": device.label,
        "status": str(device.status),
        "role": str(device.role),
        "facts": [
            ["model", f"{device.model} {device.release}".strip()],
            ["serial", device.serial],
            ["uptime", device.uptime],
            ["addresses", ", ".join(device.addresses)],
            ["site", " / ".join(part for part in (device.site, device.area) if part)],
            ["system id", device.system_id],
            ["nickname", device.nickname],
            ["vIST peer", _label_of(plan, device.vist_peer)],
            ["I-SIDs", f"{len(device.isids)}" if device.isids else ""],
            ["platform", device.platform],
            ["vendor", device.vendor],
        ],
        "services": [
            [
                str(service.isid),
                service.kind,
                f"VLAN {service.vlan_id}" if service.vlan_id is not None else "",
                ", ".join((*service.ports, *(f"MLT {mlt}" for mlt in service.mlts))),
                service.name,
            ]
            for service in device.services
        ],
        "vrfs": [
            [
                vrf.name,
                f"{vrf.prefix_count} prefix{'' if vrf.prefix_count == 1 else 'es'}",
                "default route" if vrf.has_default_route else "",
            ]
            for vrf in device.vrfs
        ],
        "links": [
            [
                link.port_on(device.id),
                _label_of(plan, link.other_end(device.id)),
                link.port_on(link.other_end(device.id)),
                speed_word(link.speed_mbps),
                ", ".join(str(source) for source in link.sources),
                link_label(LAYERS[1], link),
            ]
            for link in plan.links_of(device.id)
        ],
        "ports": [
            [
                port.name,
                port.description,
                speed_word(port.speed_mbps),
                "up" if port.oper_up else ("down" if port.oper_up is False else ""),
                f"MLT {port.mlt_id}" if port.mlt_id is not None else "",
            ]
            for port in _ports_worth_showing(plan, device)
        ],
        "evidence": [
            item.describe() + (f": {item.detail}" if item.detail else "")
            for item in device.evidence
        ],
        "problems": list(device.problems),
    }


def _ports_worth_showing(plan: Plan, device: Device) -> list[Port]:
    """Ports with a link, a name, a bundle or a fault. The rest is scrolling."""
    linked = {link.port_on(device.id) for link in plan.links_of(device.id)}
    chosen = [
        port
        for port in device.ports
        if port.name in linked or port.description or port.mlt_id is not None
    ]
    return chosen[:MAX_PORTS]


def _label_of(plan: Plan, device_id: str) -> str:
    device = plan.device(device_id) if device_id else None
    return device.label if device else device_id


def _json(data: dict[str, Any]) -> str:
    """Embedded JSON that cannot end the script element early."""
    return json.dumps(data, sort_keys=True).replace("<", "\\u003c").replace("&", "\\u0026")


_CSS = """
:root{--ink:#202124;--dim:#5f6368;--line:#dadce0;--bg:#f1f3f4;--panel:#ffffff;
--critical:#c5221f;--warning:#b06000;--info:#5f6368}
*{box-sizing:border-box}
body{margin:0;font:14px/1.45 'Segoe UI',system-ui,-apple-system,'Helvetica Neue',Arial,sans-serif;
color:var(--ink);background:var(--bg)}
header{display:flex;flex-wrap:wrap;gap:12px 20px;align-items:center;padding:12px 18px;
background:var(--panel);border-bottom:1px solid var(--line)}
header h1{margin:0;font-size:17px}
header p{margin:2px 0 0;color:var(--dim);font-size:12px;white-space:pre}
.titles{margin-right:auto}
.layers,.zoombar{display:flex;gap:6px;align-items:center}
button.layer,button.zoom{font:inherit;font-size:13px;padding:5px 12px;border:1px solid var(--line);
background:#fff;border-radius:999px;cursor:pointer}
button.zoom{padding:5px 10px;min-width:34px}
button.layer[aria-pressed=true]{background:var(--ink);color:#fff;border-color:var(--ink)}
#zoom-level{font:inherit;color:var(--dim);font-size:12px;width:4.4em;text-align:center;
border:1px solid var(--line);border-radius:6px;padding:4px 2px}
#search{font:inherit;padding:6px 10px;border:1px solid var(--line);
border-radius:6px;min-width:260px}
main{display:flex;align-items:stretch;height:calc(100vh - 62px)}
/* The plan sits in the middle of its pane with room around it. A 440-device
   canvas scaled to fit used to start hard against the top left corner with its
   right-hand half out of the pane, which reads as a plan that is broken rather
   than a plan that is big (0038). */
/* The plan is centred with `margin:auto` on the child, not with
   `justify-content`, and nothing clamps its width. Both matter above 100%:
   `max-width` silently pinned a 230-device plan to the pane's width whatever
   the zoom said, and `justify-content:center` on an overflowing flex child
   makes its left edge unreachable - you cannot scroll to what is off the
   start of the box. `margin:auto` centres while it fits and gives way to the
   scrollbars when it does not (0041). */
#canvas{flex:1;overflow:auto;background:#fff;display:flex;padding:28px}
#canvas.panning{cursor:grabbing}
#plan-svg{display:block;flex:none;margin:auto;height:auto}
aside{width:360px;flex:none;border-left:1px solid var(--line);background:var(--panel);
overflow:auto;padding:14px 16px}
aside h2{font-size:13px;text-transform:uppercase;letter-spacing:.04em;color:var(--dim);
margin:18px 0 6px}
aside h3{font-size:15px;margin:0 0 2px}
.hint{color:var(--dim);font-size:13px}
table{width:100%;border-collapse:collapse;font-size:12.5px}
td{padding:2px 6px 2px 0;vertical-align:top;border-bottom:1px solid #f1f3f4}
td.key{color:var(--dim);width:92px}
#finding-list{list-style:none;margin:0;padding:0}
#finding-list li{padding:6px 0 6px 10px;border-left:3px solid var(--info);margin-bottom:6px;
cursor:pointer;font-size:13px}
#finding-list li.critical{border-left-color:var(--critical)}
#finding-list li.warning{border-left-color:var(--warning)}
#finding-list li span{display:block;color:var(--dim);font-size:12px}
#finding-list li.folded{cursor:default}
#finding-list button.fold{display:block;width:100%;font:inherit;font-size:13px;text-align:left;
background:none;border:0;padding:0;color:inherit;cursor:pointer}
#finding-list button.fold strong::after{content:' \\25be';color:var(--dim)}
#finding-list button.fold[aria-expanded=true] strong::after{content:' \\25b4'}
#finding-list ul.inner{list-style:none;margin:5px 0 0;padding:0}
#finding-list ul.inner li{border-left:0;padding:3px 0;margin:0;cursor:pointer}
footer{margin-top:18px;padding-top:10px;border-top:1px solid var(--line);
color:var(--dim);font-size:11px;white-space:pre-wrap}
.l{display:none}
#plan-svg[data-layer=physical] .l-physical,#plan-svg[data-layer=fabric] .l-fabric,
#plan-svg[data-layer=routing] .l-routing,
#plan-svg[data-layer=inventory] .l-inventory{display:inline}
g.device{cursor:grab}
g.device rect{transition:none}
g.device.dim{opacity:.22}
g.device.picked rect.node{stroke:#202124;stroke-width:3}
g.device.focused rect.node{stroke:#1a73e8;stroke-width:3}
g.link.dim{opacity:.12}
g.device.hidden,g.link.hidden,g.frame.hidden{display:none}
/* A narrow window is a flex row with a 360px panel in it, which leaves the
   picture nothing at all - the plan vanishes and the panel is the page. Below
   that width the two stack instead, picture first. */
@media (max-width:900px){main{flex-direction:column;height:auto}
#canvas{height:70vh;flex:none}
aside{width:auto;border-left:0;border-top:1px solid var(--line)}}
@media print{header .layers,header .zoombar,#search,aside{display:none}main{height:auto}
#canvas{overflow:visible;padding:0;display:block}
#plan-svg{width:100%!important;min-width:0!important}}
"""

_SCRIPT = """
'use strict';
var plan = JSON.parse(document.getElementById('plan').textContent);
var LABEL_AT = 0.38;  /* must match render/svg.py */
var svg = document.getElementById('plan-svg');
var detail = document.getElementById('detail');
var nodes = Array.prototype.slice.call(svg.querySelectorAll('g.device'));
var links = Array.prototype.slice.call(svg.querySelectorAll('g.link'));

function text(tag, value, cls) {
  var node = document.createElement(tag);
  if (cls) { node.className = cls; }
  node.textContent = value == null ? '' : String(value);
  return node;
}

function rows(parent, pairs) {
  var table = document.createElement('table');
  pairs.forEach(function (pair) {
    if (!pair[1]) { return; }
    var row = table.insertRow();
    var key = row.insertCell(); key.className = 'key'; key.textContent = pair[0];
    row.insertCell().textContent = pair[1];
  });
  if (table.rows.length) { parent.appendChild(table); }
}

function listTable(parent, heading, items) {
  if (!items.length) { return; }
  parent.appendChild(text('h2', heading));
  var table = document.createElement('table');
  items.forEach(function (item) {
    var row = table.insertRow();
    item.forEach(function (cell) { row.insertCell().textContent = cell || ''; });
  });
  parent.appendChild(table);
}

function show(id) {
  var device = plan.devices[id];
  if (!device) { return; }
  nodes.forEach(function (node) { node.classList.toggle('picked', node.dataset.id === id); });
  detail.textContent = '';
  detail.appendChild(text('h3', device.label));
  detail.appendChild(text('p', device.status + ' - ' + device.role, 'hint'));
  rows(detail, device.facts);
  listTable(detail, 'Links', device.links);
  listTable(detail, 'Services', device.services);
  listTable(detail, 'VRFs', device.vrfs);
  listTable(detail, 'Ports', device.ports);
  if (device.evidence.length) {
    detail.appendChild(text('h2', 'Why it is on the plan'));
    device.evidence.forEach(function (line) { detail.appendChild(text('p', line, 'hint')); });
  }
  if (device.problems.length) {
    detail.appendChild(text('h2', 'What did not work'));
    device.problems.forEach(function (line) { detail.appendChild(text('p', line, 'hint')); });
  }
}

/* layers: the geometry never moves, only which labels are visible (0015) */
var buttons = Array.prototype.slice.call(document.querySelectorAll('button.layer'));
function pickLayer(key) {
  svg.dataset.layer = key;
  buttons.forEach(function (button) {
    button.setAttribute('aria-pressed', String(button.dataset.layer === key));
  });
}
buttons.forEach(function (button) {
  button.addEventListener('click', function () { pickLayer(button.dataset.layer); });
});
pickLayer(svg.dataset.layer);

/* search: dim what does not match, so the picture keeps its shape */
document.getElementById('search').addEventListener('input', function (event) {
  var wanted = event.target.value.trim().toLowerCase();
  var hits = {};
  nodes.forEach(function (node) {
    var hit = !wanted || node.dataset.find.indexOf(wanted) !== -1;
    node.classList.toggle('dim', !hit);
    if (hit) { hits[node.dataset.id] = true; }
  });
  links.forEach(function (link) {
    var hit = !wanted || (hits[link.dataset.a] && hits[link.dataset.b]);
    link.classList.toggle('dim', !hit);
  });
});

/* findings, worst first, one line per rule.
   At estate scale a rule fires on thirty devices, and thirty lines that differ
   only in a host name is a wall nobody reads - the panel stops being the list
   of what is wrong (0013). So a rule that fired more than once is one line with
   its count and its advice, opened to see which devices. Clicking any device's
   line shows that device. */
var list = document.getElementById('finding-list');
var groups = [];
var byRule = {};
plan.findings.forEach(function (finding) {
  var key = finding.rule + '|' + finding.severity;
  if (!byRule[key]) {
    byRule[key] = { rule: finding.rule, severity: finding.severity, items: [] };
    groups.push(byRule[key]);
  }
  byRule[key].items.push(finding);
});

function findingLine(parent, finding, withAdvice) {
  parent.appendChild(text('strong', finding.title));
  if (finding.evidence) { parent.appendChild(text('span', finding.evidence)); }
  if (withAdvice && finding.advice) { parent.appendChild(text('span', finding.advice)); }
  if (finding.devices.length) {
    parent.addEventListener('click', function () { show(finding.devices[0]); });
  }
}

groups.forEach(function (group) {
  var item = document.createElement('li');
  item.className = group.severity;
  if (group.items.length === 1) {
    findingLine(item, group.items[0], true);
    list.appendChild(item);
    return;
  }
  item.className += ' folded';
  var head = document.createElement('button');
  head.className = 'fold';
  head.type = 'button';
  head.setAttribute('aria-expanded', 'false');
  head.appendChild(text('strong',
    group.items.length + ' x ' + group.rule.replace(/-/g, ' ')));
  if (group.items[0].advice) { head.appendChild(text('span', group.items[0].advice)); }
  var inner = document.createElement('ul');
  inner.className = 'inner';
  inner.hidden = true;
  group.items.forEach(function (finding) {
    var row = document.createElement('li');
    findingLine(row, finding, false);
    inner.appendChild(row);
  });
  head.addEventListener('click', function () {
    var opening = inner.hidden;
    inner.hidden = !opening;
    head.setAttribute('aria-expanded', String(opening));
  });
  item.appendChild(head);
  item.appendChild(inner);
  list.appendChild(item);
});

/* focus: keep a device and what it is cabled to, hide the rest.

   The ask behind this is "which of these four hundred boxes are mine, and what
   do they touch" - a question a plan this size cannot answer while every box is
   on screen. Nothing is deleted and nothing is written: it is the same picture
   with the rest of it out of the way, and escape brings it all back (0038).
   Hidden, not dimmed, because at this scale dimmed spaghetti is still
   spaghetti. */
var focused = {};
var clearFocus = document.getElementById('focus-clear');
var frames = Array.prototype.slice.call(document.querySelectorAll('g.frame'));

function neighboursOf(wanted) {
  var keep = {};
  Object.keys(wanted).forEach(function (id) { keep[id] = true; });
  links.forEach(function (link) {
    if (wanted[link.dataset.a]) { keep[link.dataset.b] = true; }
    if (wanted[link.dataset.b]) { keep[link.dataset.a] = true; }
  });
  return keep;
}

function focusOn(id, add) {
  if (!id) {
    focused = {};
  } else {
    if (!add) { focused = {}; }
    if (focused[id]) { delete focused[id]; } else { focused[id] = true; }
  }
  var picked = Object.keys(focused);
  var keep = picked.length ? neighboursOf(focused) : null;
  nodes.forEach(function (node) {
    var id_ = node.dataset.id;
    node.classList.toggle('hidden', !!keep && !keep[id_]);
    node.classList.toggle('focused', !!focused[id_]);
  });
  links.forEach(function (link) {
    var ends = keep && keep[link.dataset.a] && keep[link.dataset.b];
    var touches = !keep || focused[link.dataset.a] || focused[link.dataset.b];
    link.classList.toggle('hidden', !!keep && !(ends && touches));
  });
  frames.forEach(function (frame) {
    var key = frame.dataset.group;
    var alive = nodes.some(function (node) {
      return node.dataset.group === key && !node.classList.contains('hidden');
    });
    frame.classList.toggle('hidden', !alive);
  });
  clearFocus.hidden = !picked.length;
  clearFocus.textContent = picked.length > 1 ? 'unfocus ' + picked.length : 'unfocus';
}

clearFocus.addEventListener('click', function () { focusOn(null); });

/* Double-click anywhere that is not a device to come back out of a focused
   view. The button and Escape both still work; this is the one you reach for
   without being told, because double-click is what got you in. It cannot
   collide with focusing a device - that listener is on the device and this one
   checks it was not the target - and panning is a drag, not a double-click. */
document.getElementById('canvas').addEventListener('dblclick', function (event) {
  if (!event.target.closest('g.device')) { focusOn(null); }
});

/* click or keyboard for detail */
nodes.forEach(function (node) {
  node.addEventListener('click', function () { show(node.dataset.id); });
  node.addEventListener('dblclick', function (event) {
    event.preventDefault();
    focusOn(node.dataset.id, event.shiftKey);
  });
  node.addEventListener('keydown', function (event) {
    if (event.key === 'Enter' || event.key === ' ') {
      event.preventDefault();
      show(node.dataset.id);
    }
  });
});

/* dragging, transient on purpose: nothing here is saved (0019).
   The links move with the box - a line left behind would be a lie about the
   topology, and this is a plan. */
var touching = {};
nodes.forEach(function (node) { touching[node.dataset.id] = []; });
links.forEach(function (link) {
  var line = link.querySelector('line');
  if (!line) { return; }
  var labels = Array.prototype.slice.call(link.querySelectorAll('text'));
  var base = {
    x1: parseFloat(line.getAttribute('x1')), y1: parseFloat(line.getAttribute('y1')),
    x2: parseFloat(line.getAttribute('x2')), y2: parseFloat(line.getAttribute('y2')),
    labels: labels.map(function (label) {
      return { node: label, x: parseFloat(label.getAttribute('x')),
               y: parseFloat(label.getAttribute('y')) };
    })
  };
  [[link.dataset.a, 1], [link.dataset.b, 2]].forEach(function (pair) {
    if (touching[pair[0]]) { touching[pair[0]].push({ line: line, base: base, end: pair[1] }); }
  });
});

var shifts = {};
function moveLinks(id) {
  (touching[id] || []).forEach(function (entry) {
    var a = shifts[entry.line.parentNode.dataset.a] || { x: 0, y: 0 };
    var b = shifts[entry.line.parentNode.dataset.b] || { x: 0, y: 0 };
    entry.line.setAttribute('x1', entry.base.x1 + a.x);
    entry.line.setAttribute('y1', entry.base.y1 + a.y);
    entry.line.setAttribute('x2', entry.base.x2 + b.x);
    entry.line.setAttribute('y2', entry.base.y2 + b.y);
    entry.base.labels.forEach(function (label) {
      label.node.setAttribute('x', label.x + a.x * (1 - LABEL_AT) + b.x * LABEL_AT);
      label.node.setAttribute('y', label.y + a.y * (1 - LABEL_AT) + b.y * LABEL_AT);
    });
  });
}

var held = null;
var origin = { x: 0, y: 0 };
var start = { x: 0, y: 0 };
function scale() {
  var box = svg.getBoundingClientRect();
  var view = svg.viewBox.baseVal;
  return view && box.width ? view.width / box.width : 1;
}
svg.addEventListener('pointerdown', function (event) {
  var node = event.target.closest ? event.target.closest('g.device') : null;
  if (!node) { return; }
  held = node;
  var factor = scale();
  origin = { x: event.clientX * factor, y: event.clientY * factor };
  start = shifts[node.dataset.id] || { x: 0, y: 0 };
  node.setPointerCapture(event.pointerId);
});
svg.addEventListener('pointermove', function (event) {
  if (!held) { return; }
  var factor = scale();
  var shift = {
    x: start.x + event.clientX * factor - origin.x,
    y: start.y + event.clientY * factor - origin.y
  };
  shifts[held.dataset.id] = shift;
  held.setAttribute('transform',
    'translate(' + shift.x.toFixed(1) + ',' + shift.y.toFixed(1) + ')');
  moveLinks(held.dataset.id);
});
svg.addEventListener('pointerup', function () { held = null; });
svg.addEventListener('pointercancel', function () { held = null; });

/* zoom and pan, because at estate scale the plan is bigger than the pane.
   Zoom sets the SVG's own width, so the vectors are re-drawn rather than
   magnified: the labels stay sharp at 400%, and the header, the panel and the
   scrollbars are untouched. `fit` - the whole plan in the pane - stays the
   default, and nothing here is saved (0019). */
var canvas = document.getElementById('canvas');
var view = svg.viewBox.baseVal;
var readout = document.getElementById('zoom-level');
/* The ceiling is for reading a port label on a plan of four hundred, where
   `fit` is about 15%: 400% was not enough headroom once that was the normal
   case. The floor is below any plan's `fit`, so stepping down always moves. */
var STEPS = [0.05, 0.1, 0.2, 0.25, 0.33, 0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 3, 4, 6, 8];
var zoom = 0;  /* 0 means fit: the factor follows the pane */

function paneSize() {
  var style = getComputedStyle(canvas);
  var padX = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
  var padY = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
  return { width: canvas.clientWidth - padX, height: canvas.clientHeight - padY };
}

/* `fit` is the whole plan in the pane, both ways. Fitting the width alone put
   the bottom four thousand pixels of an estate plan below the fold, which looks
   like a plan with its lower half missing (0038). */
function fitFactor() {
  if (!view || !view.width || !view.height) { return 1; }
  var pane = paneSize();
  return Math.min(pane.width / view.width, pane.height / view.height);
}

function factor() {
  return zoom || fitFactor();
}

function applyZoom(next, at) {
  var before = factor();
  var point = at || { x: canvas.clientWidth / 2, y: canvas.clientHeight / 2 };
  var held_at = {
    x: (canvas.scrollLeft + point.x) / before,
    y: (canvas.scrollTop + point.y) / before
  };
  zoom = next;
  svg.style.width = (view.width * factor()).toFixed(0) + 'px';
  readout.value = zoom ? Math.round(zoom * 100) + '%' : 'fit';
  var after = factor();
  canvas.scrollLeft = held_at.x * after - point.x;
  canvas.scrollTop = held_at.y * after - point.y;
}

function stepZoom(direction) {
  var now = factor();
  var next = direction > 0 ? STEPS[STEPS.length - 1] : STEPS[0];
  if (direction > 0) {
    for (var i = 0; i < STEPS.length; i++) {
      if (STEPS[i] > now + 0.001) { next = STEPS[i]; break; }
    }
  } else {
    for (var j = STEPS.length - 1; j >= 0; j--) {
      if (STEPS[j] < now - 0.001) { next = STEPS[j]; break; }
    }
  }
  applyZoom(next);
}

document.getElementById('zoom-in').addEventListener('click', function () { stepZoom(1); });
document.getElementById('zoom-out').addEventListener('click', function () { stepZoom(-1); });
document.getElementById('zoom-fit').addEventListener('click', function () { applyZoom(0); });

/* type a percentage. Anything that is not a number means fit, so clearing the
   box or typing 'fit' does the obvious thing. */
function typedZoom() {
  var asked = parseFloat(readout.value.replace('%', ''));
  if (!isFinite(asked) || asked <= 0) { applyZoom(0); return; }
  var wanted = asked > 5 ? asked / 100 : asked;  /* 150 or 1.5, both mean 150% */
  applyZoom(Math.min(STEPS[STEPS.length - 1], Math.max(0.02, wanted)));
}
readout.addEventListener('change', typedZoom);
readout.addEventListener('keydown', function (event) {
  if (event.key === 'Enter') { event.preventDefault(); typedZoom(); readout.blur(); }
});
readout.addEventListener('focus', function () { readout.select(); });

/* `fit` follows the pane, so it has to be recomputed when the pane changes */
window.addEventListener('resize', function () { if (!zoom) { applyZoom(0); } });
applyZoom(0);

canvas.addEventListener('wheel', function (event) {
  if (!event.ctrlKey && !event.metaKey) { return; }
  event.preventDefault();
  var box = canvas.getBoundingClientRect();
  var scaled = factor() * (event.deltaY < 0 ? 1.1 : 1 / 1.1);
  var next = Math.min(STEPS[STEPS.length - 1], Math.max(STEPS[0], scaled));
  applyZoom(next, { x: event.clientX - box.left, y: event.clientY - box.top });
}, { passive: false });

document.addEventListener('keydown', function (event) {
  if (event.target && (event.target.id === 'search' || event.target.id === 'zoom-level')) {
    return;
  }
  if (event.key === 'Escape') { focusOn(null); }
  if (event.key === '+' || event.key === '=') { stepZoom(1); }
  else if (event.key === '-' || event.key === '_') { stepZoom(-1); }
  else if (event.key === '0') { applyZoom(0); }
});

/* dragging the background moves the window over the plan. A device under the
   pointer is a box to drag, not a handle on the page, so it is left alone. */
var panning = null;
canvas.addEventListener('pointerdown', function (event) {
  if (event.pointerType === 'touch') { return; }  /* the browser scrolls touch itself */
  if (event.target.closest && event.target.closest('g.device')) { return; }
  panning = {
    x: event.clientX, y: event.clientY,
    left: canvas.scrollLeft, top: canvas.scrollTop
  };
  canvas.setPointerCapture(event.pointerId);
  canvas.classList.add('panning');
});
canvas.addEventListener('pointermove', function (event) {
  if (!panning) { return; }
  canvas.scrollLeft = panning.left - (event.clientX - panning.x);
  canvas.scrollTop = panning.top - (event.clientY - panning.y);
});
function stopPanning() {
  panning = null;
  canvas.classList.remove('panning');
}
canvas.addEventListener('pointerup', stopPanning);
canvas.addEventListener('pointercancel', stopPanning);
"""
