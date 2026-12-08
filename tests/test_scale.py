"""The estate-sized plan: 150+ nodes, which is the size that matters (0012).

Everything else in this suite runs on three devices, and three devices never
catch the thing that actually breaks a plan - shape. A tier laid out as one row
of thirty, a canvas six times wider than it is tall, a findings panel with
thirty-six near-identical lines in it: all of them pass every assertion about
correctness and all of them produce a plan nobody can read.

So this builds twelve sites of fourteen devices - vIST pairs, dual-homed access
switches, a backbone ring, some unreachable boxes - and asserts the properties
that make the result legible, plus a wall-clock budget loose enough not to
flap and tight enough to catch an accidental quadratic.
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest

from netmapper import rules
from netmapper.layers import LAYERS
from netmapper.layout import MAX_COLUMNS, TIER_WRAP, Geometry, arrange
from netmapper.model import (
    Device,
    Link,
    Plan,
    Port,
    Role,
    Route,
    RunInfo,
    Source,
    Status,
    Vrf,
    plan_from_jsonable,
    plan_to_jsonable,
)
from netmapper.render import drawio, html, svg, term
from netmapper.site import Placement, place
from netmapper.store import RunStore

SITES = 12
PER_SITE = 14
CORES_PER_SITE = 2

# How long the whole plan side may take for an estate this size. It runs in
# about 40 ms; a second is not a performance target, it is a tripwire for the
# accidental O(n^2) that only shows up past a hundred devices.
BUDGET_SECONDS = 1.0


def _device_id(site: int, index: int) -> str:
    return f"00{site:02d}.{index:04d}.0084"


def _estate() -> Plan:
    """Twelve sites, fourteen devices each: 168 devices, 312 links."""
    devices: dict[str, Device] = {}
    links: list[Link] = []
    cores: list[str] = []

    for site_index in range(SITES):
        site = f"gx-{site_index + 10}"
        site_cores: list[str] = []
        for index in range(PER_SITE):
            device_id = _device_id(site_index, index)
            is_core = index < CORES_PER_SITE
            devices[device_id] = Device(
                id=device_id,
                name=f"{site}-{'c' if is_core else 's'}{index:02d}-p1",
                mgmt_address=f"10.{site_index}.0.{index + 10}",
                status=Status.READ if index % 11 else Status.UNREACHABLE,
                role=Role.BCB if is_core else Role.BEB,
                platform="fabric_engine",
                model="VSP-7254XSQ" if is_core else "5520-24T-FabricEngine",
                release="8.10.1.0",
                serial=f"SIM{site_index:02d}{index:02d}",
                system_id=device_id,
                nickname=f"0.{site_index:02d}.{index:02d}",
                area="49.0001",
                isids=tuple(20000 + offset for offset in range(6)),
                ports=[
                    Port(name=f"1/{port}", oper_up=True, speed_mbps=10000) for port in range(1, 25)
                ],
                vrfs=[Vrf(name="GlobalRouter", prefix_count=120), Vrf(name="blue")],
            )
            if is_core:
                site_cores.append(device_id)

        first, second = site_cores
        devices[first].vist_peer, devices[second].vist_peer = second, first
        links.append(
            Link(
                a=first,
                b=second,
                a_port="1/1",
                b_port="1/1",
                sources=(Source.VIST,),
                tags=("vist",),
                speed_mbps=10000,
            )
        )
        for index in range(CORES_PER_SITE, PER_SITE):
            device_id = _device_id(site_index, index)
            for core_id, port in ((first, "1/2"), (second, "1/3")):
                links.append(
                    Link(
                        a=min(core_id, device_id),
                        b=max(core_id, device_id),
                        a_port=port,
                        b_port=f"1/{index}",
                        sources=(Source.ISIS, Source.LLDP),
                        tags=("spbm", "mlt"),
                        speed_mbps=10000,
                        bundle_id=10,
                    )
                )
        cores.append(first)

    for position, core in enumerate(cores):  # a ring, so no site is a leaf
        other = cores[(position + 1) % len(cores)]
        links.append(
            Link(
                a=min(core, other),
                b=max(core, other),
                a_port="1/24",
                b_port="1/23",
                sources=(Source.ISIS,),
                tags=("spbm",),
                speed_mbps=10000,
            )
        )

    return Plan(
        run=RunInfo(
            run_id="2026-12-07T09-00-00",
            started="2026-12-07T09:00:00",
            seed="10.0.0.10",
            tool_version="0.2.0",
        ),
        devices=devices,
        links=links,
    )


@pytest.fixture(scope="module")
def estate() -> Plan:
    plan = _estate()
    rules.annotate(plan)
    return plan


@pytest.fixture(scope="module")
def estate_placement(estate: Plan) -> Placement:
    return place(estate.devices)


@pytest.fixture(scope="module")
def estate_geometry(estate: Plan, estate_placement: Placement) -> Geometry:
    return arrange(estate.devices, estate_placement)


def test_the_estate_is_the_size_the_decision_names(estate: Plan) -> None:
    """0012 says 150+ nodes, so the fixture has to actually be that big."""
    assert len(estate.devices) >= 150
    assert len(estate.links) >= 300


def test_the_canvas_keeps_a_shape_that_fits_on_something(estate_geometry: Geometry) -> None:
    """A page six times wider than it is tall prints on nothing and reads on no screen."""
    aspect = estate_geometry.width / estate_geometry.height
    assert 0.5 < aspect < 2.5, f"canvas {estate_geometry.width}x{estate_geometry.height}"


def test_no_row_of_boxes_runs_off_the_page(
    estate: Plan, estate_geometry: Geometry, estate_placement: Placement
) -> None:
    """A tier wraps, so no drawn row is longer than `TIER_WRAP` boxes."""
    for group in estate_placement.groups:
        rows: dict[float, int] = {}
        for device_id in group.members:
            box = estate_geometry.boxes.get(device_id)
            if box is not None:
                rows[box.y] = rows.get(box.y, 0) + 1
        assert rows, group.label
        assert max(rows.values()) <= TIER_WRAP, f"{group.label}: {rows}"


def test_a_vist_pair_is_never_split_across_two_rows(
    estate: Plan, estate_geometry: Geometry
) -> None:
    """The pair is the one adjacency the ordering exists to produce."""
    for device in estate.devices.values():
        if not device.vist_peer:
            continue
        here = estate_geometry.boxes.get(device.id)
        there = estate_geometry.boxes.get(device.vist_peer)
        assert here is not None
        assert there is not None
        assert here.y == there.y, f"{device.label} and its vIST peer are on different rows"


def test_every_device_lands_inside_its_own_group_frame(
    estate_geometry: Geometry, estate_placement: Placement
) -> None:
    """Boxes stay in the frame that is labelled with their site, or the frame lies."""
    frames = {frame.group.key: frame for frame in estate_geometry.groups}
    for group in estate_placement.groups:
        frame = frames.get(group.key)
        if frame is None:
            continue
        for device_id in group.members:
            box = estate_geometry.boxes.get(device_id)
            if box is None:
                continue
            assert frame.x <= box.x
            assert box.x + box.width <= frame.x + frame.width
            assert frame.y <= box.y
            assert box.y + box.height <= frame.y + frame.height


def test_no_two_boxes_sit_on_top_of_each_other(estate_geometry: Geometry) -> None:
    corners = [(box.x, box.y) for box in estate_geometry.boxes.values()]
    assert len(set(corners)) == len(corners)


def test_the_whole_plan_side_stays_well_inside_a_second(
    estate: Plan, estate_placement: Placement, estate_geometry: Geometry
) -> None:
    """Every artifact, timed together: the tripwire for an accidental quadratic."""
    start = time.perf_counter()
    html.render(estate, estate_geometry, title="estate", placement=estate_placement)
    drawio.render(estate, estate_geometry, title="estate")
    for layer in LAYERS:
        svg.render(estate, estate_geometry, layer, title="estate")
    term.summary(estate, estate_placement)
    json.dumps(plan_to_jsonable(estate))
    assert time.perf_counter() - start < BUDGET_SECONDS


def test_the_findings_panel_has_a_rule_to_group_by(estate: Plan) -> None:
    """At this size one rule fires a dozen times, and the page folds by `rule`.

    The folding is done by the embedded script, so what is asserted here is the
    contract it needs: every finding carries the rule that produced it, and the
    advice is the same for every finding of one rule, which is why the fold can
    show it once at the top.
    """
    assert estate.findings
    by_rule: dict[str, set[str]] = {}
    for finding in estate.findings:
        assert finding.rule
        by_rule.setdefault(finding.rule, set()).add(finding.advice)
    assert max(len(estate.findings) for _ in [0]) > len(by_rule), "nothing repeats; wrong fixture"
    for rule, advices in by_rule.items():
        assert len(advices) == 1, f"{rule} gives different advice on different devices"


def test_the_page_is_still_one_file_at_estate_size(
    estate: Plan, estate_geometry: Geometry, estate_placement: Placement
) -> None:
    """0019 does not get a pass for being big: no fetch, no sidecar, zoom in the file."""
    page = html.render(estate, estate_geometry, title="estate", placement=estate_placement)
    assert "https://" not in page.replace("http://www.w3.org/2000/svg", "")
    assert 'id="zoom-fit"' in page  # the plan is bigger than the pane at this size
    assert page.count('class="device"') == len(estate.devices)


# The numbers docs/REFERENCE.md promises for `--with-routes`, pinned here so a
# change to the model cannot quietly make them wrong. 0027 is the decision; that
# table is what somebody reads before passing the flag.
SUMMARY_BUDGET_MB = 1.5
PER_ROUTE_BYTES = 60


def test_the_summary_snapshot_stays_a_file_somebody_can_mail(estate: Plan, tmp_path: Path) -> None:
    """0019's promise, as a number: 1.24 MB as written at estate size, 0.66 MB of it
    data - the rest is the indenting that makes it readable."""
    store = RunStore(tmp_path)
    directory = store.save(estate)
    size = (directory / "run.json").stat().st_size
    assert size < SUMMARY_BUDGET_MB * 1_000_000
    assert "\n  " in (directory / "run.json").read_text()  # indented, for reading


def test_the_verbose_snapshot_costs_what_the_readme_says(estate: Plan, tmp_path: Path) -> None:
    """One route is tens of bytes, and there is one per prefix per VRF per device.

    Run at a hundred prefixes rather than the thousand the reference tabulates,
    because this has to stay a unit test; the cost is linear in the count and
    the assertion is on the cost of one route, which is what scales.
    """
    store = RunStore(tmp_path)
    summary = (store.save(estate) / "run.json").stat().st_size

    verbose = plan_from_jsonable(plan_to_jsonable(estate))
    verbose.run.run_id = "verbose"
    kept = 0
    for device in verbose.devices.values():
        for vrf in device.vrfs:
            vrf.routes = [
                Route(prefix=f"10.{n // 254}.{n % 254}.0/24", via=("0000.0000.0084",))
                for n in range(100)
            ]
            vrf.prefix_count = len(vrf.routes)
            kept += len(vrf.routes)

    text = (store.save(verbose) / "run.json").read_text()
    assert text.count("\n") == 1  # compact: one line, because indenting it is 3x
    assert (len(text) - summary) / kept < PER_ROUTE_BYTES


def test_a_small_plan_is_not_dragged_into_a_grid(estate: Plan) -> None:
    """The column search must not turn two sites into a six-column page."""
    two_sites = {
        device.id: device
        for device in estate.devices.values()
        if device.id.startswith(("0000.", "0001."))
    }
    geometry = arrange(two_sites, place(two_sites))
    columns = len({frame.x for frame in geometry.groups})
    assert 1 <= columns <= MAX_COLUMNS
    assert len(geometry.groups) == len({(frame.x, frame.y) for frame in geometry.groups})
