"""The four views over one topology (decision 0015).

A layer decides only *what text and colour* a device and a link get. Geometry is
not its business - that is `layout`, and it is identical across layers on
purpose, so switching view never moves the picture you just learned to read.

The physical layer is first and sparsest by design: it is what opens, and a plan
that opens cluttered is a plan nobody scrolls. Everything else is one click.

All three renderers read these functions, so the HTML, the `.drawio` and the SVG
say the same things about the same boxes.
"""

from __future__ import annotations

from dataclasses import dataclass

from .model import Device, Link, Role, Source, Status

# Chosen to stay distinguishable in print and for the commonest colour-vision
# deficiencies: they differ in lightness as well as in hue, so the plan survives
# a black-and-white printer.
ROLE_COLOURS: dict[Role, str] = {
    Role.BCB: "#1f4e79",
    Role.BEB: "#2e75b6",
    Role.ROUTER: "#7030a0",
    Role.FIREWALL: "#843c0c",
    Role.LOADBALANCER: "#1f7a7a",
    Role.ACCESS: "#548235",
    Role.UNKNOWN: "#7f7f7f",
}
STATUS_COLOURS: dict[Status, str] = {
    Status.SEEN: "#bfbfbf",
    Status.UNREACHABLE: "#c00000",
    Status.REFUSED: "#c55a11",
    Status.FAILED: "#c55a11",
}


def device_colour(device: Device) -> str:
    """Role when it was read, trouble colour when it was not."""
    if device.status is Status.READ:
        return ROLE_COLOURS.get(device.role, ROLE_COLOURS[Role.UNKNOWN])
    return STATUS_COLOURS.get(device.status, STATUS_COLOURS[Status.SEEN])


def link_style(link: Link) -> tuple[str, bool]:
    """Colour, and whether to dash it. Dashed means "this is a hint, not a fact"."""
    if Source.ISIS in link.sources:
        return ("#1f4e79", False)
    if Source.VIST in link.sources:
        return ("#7030a0", False)
    if Source.LLDP in link.sources:
        return ("#404040", False)
    return ("#909090", True)


@dataclass(frozen=True)
class Layer:
    key: str
    title: str
    hint: str


LAYERS: tuple[Layer, ...] = (
    Layer("physical", "Physical", "Ports, speeds and link bundles - how the cables run."),
    Layer("fabric", "Fabric", "SPB nicknames, areas, adjacencies and vIST pairs."),
    Layer("routing", "Routing", "VRFs on each device, and which cross each link."),
    Layer("inventory", "Inventory", "Model, release, serial and uptime."),
)
LAYER_KEYS = tuple(layer.key for layer in LAYERS)
DEFAULT_LAYER = LAYERS[0]


def layer_by_key(key: str) -> Layer:
    for layer in LAYERS:
        if layer.key == key:
            return layer
    raise KeyError(f"no such layer: {key!r} (have {', '.join(LAYER_KEYS)})")


def _role_word(device: Device) -> str:
    if device.role is Role.BCB:
        return "backbone core"
    if device.role is Role.BEB:
        return "backbone edge"
    if device.role is Role.ACCESS:
        return "access switch"
    return str(device.role)


def guessed_role(device: Device) -> str:
    """`firewall?` - the role word when a host name is all that suggested it.

    The question mark is the whole point. A name pattern out of
    `netmapper.toml` is what makes the ring of devices around the fabric
    readable, and it is still somebody's naming convention rather than anything
    a box said about itself (0034), so the plan marks it as a guess the same way
    it dashes a one-sided link.
    """
    if device.role is Role.UNKNOWN:
        return ""
    if not any(item.source is Source.NAME for item in device.evidence):
        return ""
    return f"{_role_word(device)}?"


def _port_summary(device: Device) -> str:
    if not device.ports:
        return ""
    up = sum(1 for port in device.ports if port.oper_up)
    return f"{up}/{len(device.ports)} ports up"


def node_lines(layer: Layer, device: Device) -> list[str]:
    """What the box says. First line is always the name; the rest is the layer's.

    Empty strings are dropped, so a device that could not answer a command shows
    one line fewer rather than a blank or a dash.
    """
    lines: list[str]
    if layer.key == "physical":
        lines = [device.model, _port_summary(device)]
    elif layer.key == "fabric":
        fabric = " ".join(part for part in (device.nickname, device.area) if part)
        isids = f"{len(device.isids)} I-SIDs" if device.isids else ""
        lines = [fabric, isids or _role_word(device)]
    elif layer.key == "routing":
        names = [vrf.name for vrf in device.vrfs]
        shown = ", ".join(names[:3]) + (f" +{len(names) - 3}" if len(names) > 3 else "")
        lines = [shown, f"{sum(vrf.prefix_count for vrf in device.vrfs)} routes" if names else ""]
    elif layer.key == "inventory":
        lines = [device.model, " ".join(p for p in (device.release, device.serial) if p)]
    else:
        raise KeyError(layer.key)

    if device.status is not Status.READ:
        lines = [_seen_line(device)]
    return [device.label, *(line for line in lines if line)]


def _seen_line(device: Device) -> str:
    """One honest line for a device nobody logged into (decision 0005)."""
    if device.status is Status.READ:
        return ""
    known = guessed_role(device) or device.vendor or device.model or device.description
    if known:
        return f"{known} - not read"
    return f"not read ({device.status})"


def link_label(layer: Layer, link: Link) -> str:
    """What the line says. Short - a label longer than the line is noise."""
    if layer.key == "physical":
        ports = " - ".join(part for part in (link.a_port, link.b_port) if part)
        if link.bundle_id is not None:
            ports = f"{ports} (MLT {link.bundle_id})" if ports else f"MLT {link.bundle_id}"
        return ports
    if layer.key == "fabric":
        parts = [tag for tag in link.tags if tag in ("spbm", "vist", "smlt")]
        if link.adjacency_state and link.adjacency_state.upper() != "UP":
            parts.append(link.adjacency_state.lower())
        return " ".join(parts)
    if layer.key == "routing":
        return ", ".join(link.vrfs[:2]) + ("…" if len(link.vrfs) > 2 else "")
    return ""


def speed_word(speed_mbps: int | None) -> str:
    if not speed_mbps:
        return ""
    if speed_mbps >= 1000 and speed_mbps % 1000 == 0:
        return f"{speed_mbps // 1000}G"
    return f"{speed_mbps}M"
