"""The four renderers, and the one rule they all have to keep.

Decision 0019 is the demanding one: every artifact is a single file that is
complete on its own, deterministic, and carries nothing about the jump host it
was produced on. That is three assertions a renderer cannot pass by accident,
and they are the bulk of what is here.

The plan under test is built by hand rather than discovered, so these tests run
with no fabric-weft captures: what a renderer does with a vIST pair, a two
member MLT and a device nobody could log into does not depend on which switch
the plan came off.
"""

from __future__ import annotations

import json
import re
from xml.etree import ElementTree

import pytest

from netmapper import layers
from netmapper.drift import Change, Drift
from netmapper.layers import LAYERS, Layer
from netmapper.layout import Geometry, arrange, link_ends
from netmapper.locate import Answer
from netmapper.model import (
    Device,
    Evidence,
    Finding,
    Link,
    Plan,
    Port,
    Role,
    RunInfo,
    Service,
    Sighting,
    Source,
    Status,
    Vrf,
)
from netmapper.render import drawio, html, svg, term
from netmapper.site import Placement, place

RUN_ID = "2026-01-02T03-04-05"
JUMP_HOST = "jump01.example.net"
OPERATOR = "tsmith"


def _plan() -> Plan:
    """Two sites, a vIST pair with a two-member MLT, and one unread device."""
    core_a = Device(
        id="0c52.cf92.0084",
        name="ber-core-01",
        mgmt_address="10.99.0.11",
        status=Status.READ,
        role=Role.BCB,
        platform="fabric_engine",
        vendor="Extreme Networks",
        model="VSP-7254XSQ",
        release="8.10.1.0",
        serial="SIM001",
        uptime="12 days",
        system_id="0c52.cf92.0084",
        nickname="0.00.11",
        area="49.0001",
        isids=(20010, 20020),
        vist_peer="0ce7.427f.0084",
        ports=[Port(name="1/1", oper_up=True, speed_mbps=10000, mlt_id=10)],
        vrfs=[Vrf(name="GlobalRouter", prefix_count=42, has_default_route=True)],
        evidence=[Evidence(source=Source.PING, detail="answers at 10.99.0.11")],
    )
    core_b = Device(
        id="0ce7.427f.0084",
        name="ber-core-02",
        mgmt_address="10.99.0.12",
        status=Status.READ,
        role=Role.BCB,
        platform="fabric_engine",
        model="VSP-7254XSQ",
        release="8.10.1.0",
        system_id="0ce7.427f.0084",
        nickname="0.00.12",
        area="49.0001",
        vist_peer="0c52.cf92.0084",
        vrfs=[Vrf(name="GlobalRouter", prefix_count=42)],
        evidence=[Evidence(source=Source.ISIS, reported_by="0c52.cf92.0084")],
    )
    edge = Device(
        id="0cbc.fad2.0084",
        name="ham-edge-01",
        status=Status.UNREACHABLE,
        role=Role.BEB,
        vendor="Extreme Networks",
        area="49.0001",
        problems=["no answer to ICMP"],
        evidence=[Evidence(source=Source.ISIS, reported_by="0c52.cf92.0084")],
    )
    return Plan(
        run=RunInfo(
            run_id=RUN_ID,
            started="2026-01-02T03:04:05",
            seed="10.99.0.11",
            ran_as=OPERATOR,
            host=JUMP_HOST,
            tool_version="0.2.0",
            counts={"devices": 3, "read": 2, "unreachable": 1},
        ),
        devices={d.id: d for d in (core_a, core_b, edge)},
        links=[
            Link(
                a=core_a.id,
                b=core_b.id,
                a_port="1/1",
                b_port="1/1",
                sources=(Source.LLDP, Source.ISIS),
                tags=("spbm", "mlt"),
                speed_mbps=10000,
                bundle_id=10,
                vrfs=("GlobalRouter",),
            ),
            Link(
                a=core_a.id,
                b=core_b.id,
                a_port="1/2",
                b_port="1/2",
                sources=(Source.LLDP,),
                tags=("mlt",),
                speed_mbps=10000,
                bundle_id=10,
            ),
            Link(
                a=core_a.id,
                b=edge.id,
                a_port="1/5",
                b_port="",
                sources=(Source.ISIS,),
                tags=("spbm",),
            ),
        ],
        findings=[
            Finding(
                rule="unread_devices",
                severity="warning",
                title="1 device could not be read",
                devices=(edge.id,),
                evidence="ham-edge-01: no answer to ICMP",
                advice="check the management address",
            )
        ],
    )


@pytest.fixture
def plan() -> Plan:
    return _plan()


@pytest.fixture
def geometry(plan: Plan) -> Geometry:
    return arrange(plan.devices, place(plan.devices))


@pytest.fixture
def placement(plan: Plan) -> Placement:
    return place(plan.devices)


# ---------------------------------------------------------------------- shared

ARTIFACTS = ("html", "drawio", "svg")


def _render(kind: str, plan: Plan, geometry: Geometry, placement: Placement) -> str:
    if kind == "html":
        return html.render(plan, geometry, title="network plan", placement=placement)
    if kind == "drawio":
        return drawio.render(plan, geometry, title="network plan")
    return svg.render(plan, geometry, LAYERS[0], title="network plan")


@pytest.mark.parametrize("kind", ARTIFACTS)
def test_an_artifact_names_no_jump_host(
    kind: str, plan: Plan, geometry: Geometry, placement: Placement
) -> None:
    """0019: who ran it and where they ran it from never travel with the file.

    The run id and the seed do - they are facts about the network - but the
    operator's user name and the host name of the jump box are facts about the
    person, and the file goes into a ticket.
    """
    text = _render(kind, plan, geometry, placement)
    assert JUMP_HOST not in text
    assert OPERATOR not in text


@pytest.mark.parametrize("kind", ARTIFACTS)
def test_an_artifact_is_byte_for_byte_repeatable(
    kind: str, geometry: Geometry, placement: Placement
) -> None:
    """Two renders of the same plan diff to nothing, so two runs diff to the change."""
    first = _render(kind, _plan(), geometry, placement)
    second = _render(kind, _plan(), geometry, placement)
    assert first == second


@pytest.mark.parametrize("kind", ARTIFACTS)
def test_an_artifact_fetches_nothing(
    kind: str, plan: Plan, geometry: Geometry, placement: Placement
) -> None:
    """One file, complete on its own: no stylesheet, script or font from a URL.

    An XML namespace is a name and not an address - nothing fetches it - so the
    two that appear are the only URLs allowed through.
    """
    text = _render(kind, plan, geometry, placement)
    stripped = text.replace("http://www.w3.org/2000/svg", "").replace(
        "http://www.w3.org/1999/xhtml", ""
    )
    assert "http://" not in stripped
    assert "https://" not in stripped
    assert "@import" not in stripped


# ------------------------------------------------------------------------ html


def test_nothing_in_the_css_clamps_the_plan_to_the_pane(
    plan: Plan, geometry: Geometry, placement: Placement
) -> None:
    """Zoom sets an explicit pixel width; a CSS rule must not overrule it.

    `#plan-svg{max-width:100%}` did, and it is the worst kind of bug to find by
    reading code: every control still worked, the readout still said 400%, and
    the drawing never moved. On a 230-device plan `fit` is about 15%, so the
    whole zoom range above it was dead.

    `justify-content:center` is the same class of mistake. An overflowing flex
    child centred that way puts its own left edge out of reach - no scrollbar
    goes there - so zooming in on a big plan loses the left of it (0041).
    """
    page = html.render(plan, geometry, title="t", placement=placement)
    css = page[page.index("<style>") : page.index("</style>")]
    rules = {
        name: css[css.index(name) : css.index("}", css.index(name))]
        for name in ("#plan-svg{", "#canvas{")
    }
    assert "max-width" not in rules["#plan-svg{"]
    assert "margin:auto" in rules["#plan-svg{"]  # centres, and gives way to scroll
    assert "justify-content" not in rules["#canvas{"]
    assert "overflow:auto" in rules["#canvas{"]


def test_the_html_carries_every_layer(plan: Plan, geometry: Geometry, placement: Placement) -> None:
    """All four layers are in the one file, switched by CSS - no second request."""
    page = html.render(plan, geometry, title="t", placement=placement)
    for layer in LAYERS:
        assert f"l-{layer.key}" in page
        assert f'data-layer="{layer.key}"' in page or f"'{layer.key}'" in page


def test_the_html_embeds_a_json_payload_that_parses(
    plan: Plan, geometry: Geometry, placement: Placement
) -> None:
    page = html.render(plan, geometry, title="t", placement=placement)
    raw = page.split('<script id="plan" type="application/json">')[1].split("</script>")[0]
    data = json.loads(raw)
    assert set(data["devices"]) == set(plan.devices)
    assert data["findings"][0]["rule"] == "unread_devices"
    assert data["run"]["id"] == RUN_ID


def test_the_html_does_not_let_a_device_name_close_the_script(
    geometry: Geometry, placement: Placement
) -> None:
    """A name is switch output, and switch output is not trusted markup."""
    plan = _plan()
    plan.devices["0cbc.fad2.0084"].name = "</script><script>alert(1)</script>"
    page = html.render(plan, geometry, title="t", placement=placement)
    assert "<script>alert(1)</script>" not in page


def test_the_html_says_what_could_not_be_read(
    plan: Plan, geometry: Geometry, placement: Placement
) -> None:
    """0005: an unreadable device is on the plan, with the reason beside it."""
    page = html.render(plan, geometry, title="t", placement=placement)
    assert "ham-edge-01" in page
    assert "no answer to ICMP" in page


# ------------------------------------------------------------------------- svg


@pytest.mark.parametrize("layer", LAYERS, ids=lambda layer: layer.key)
def test_each_layer_renders_a_well_formed_svg(layer: Layer, plan: Plan, geometry: Geometry) -> None:
    text = svg.render(plan, geometry, layer, title="network plan")
    root = ElementTree.fromstring(text)
    assert root.tag.endswith("svg")
    assert layer.title in text


def test_the_svg_runs_nothing(plan: Plan, geometry: Geometry) -> None:
    """A print-and-paste artifact. Scripts in an SVG are a mail filter's problem."""
    text = svg.render(plan, geometry, LAYERS[0], title="t")
    assert "<script" not in text
    assert "onclick" not in text


def test_parallel_links_are_drawn_apart(plan: Plan, geometry: Geometry) -> None:
    """A two member MLT has to look like two cables, in every renderer."""
    ends = link_ends(geometry, plan.links)
    bundle = [link for link in plan.links if link.bundle_id == 10]
    drawn = {ends[id(link)] for link in bundle}
    assert len(drawn) == len(bundle)


# ---------------------------------------------------------------------- drawio


def test_the_drawio_is_plain_xml_with_a_page_per_layer(plan: Plan, geometry: Geometry) -> None:
    text = drawio.render(plan, geometry, title="network plan")
    root = ElementTree.fromstring(text)
    pages = root.findall("diagram")
    assert [page.get("id") for page in pages] == [layer.key for layer in LAYERS]
    assert all(page.find("mxGraphModel") is not None for page in pages)


def test_drawio_ids_survive_a_second_run(plan: Plan, geometry: Geometry) -> None:
    """What makes "edit the drawio" workable: the next run diffs against it."""
    later = _plan()
    later.run.run_id = "2026-02-02T03-04-05"
    first = set(re.findall(r'<mxCell id="([^"]+)"', drawio.render(plan, geometry, title="t")))
    second = set(re.findall(r'<mxCell id="([^"]+)"', drawio.render(later, geometry, title="t")))
    assert first == second


def test_a_drawio_edge_id_is_made_of_the_two_ends(plan: Plan) -> None:
    link = plan.links[0]
    assert drawio.edge_id(link) == drawio.edge_id(
        Link(a=link.a, b=link.b, a_port=link.a_port, b_port=link.b_port)
    )


# ------------------------------------------------------------------------ term


def test_the_summary_is_plain_ascii(plan: Plan, placement: Placement) -> None:
    """It gets pasted into a ticket and read over a Windows jump host (0016)."""
    text = term.summary(plan, placement)
    assert text.isascii()
    assert "\x1b" not in text
    assert "3 devices" in text
    assert "2 read" in text


def test_the_summary_groups_by_site(plan: Plan, placement: Placement) -> None:
    text = term.summary(plan, placement)
    assert "ber-core" in text
    assert "ham-edge" in text
    assert "ber-core-01" in text.split("ham-edge")[0]


def test_device_detail_says_why_it_is_on_the_plan(plan: Plan) -> None:
    text = term.device_detail(plan, plan.devices["0cbc.fad2.0084"])
    assert "why it is on the plan" in text
    assert "what did not work" in text
    assert "no answer to ICMP" in text


def test_drift_with_nothing_in_it_says_so() -> None:
    quiet = Drift(previous_run="a", current_run="b", changes=[])
    assert "nothing changed" in term.drift_report(quiet)


def test_drift_counts_what_it_reports() -> None:
    drift = Drift(
        previous_run="a",
        current_run="b",
        changes=[
            Change(kind="link-new", title="a cable appeared", detail="1/3 - 1/3"),
            Change(kind="link-new", title="another cable appeared"),
        ],
    )
    text = term.drift_report(drift)
    assert "2 link-new" in text
    assert "a cable appeared" in text


def test_find_shows_the_hop_it_came_through() -> None:
    answer = Answer(
        reference="00:11:22:33:44:55",
        mac="0011.2233.4455",
        sightings=[
            Sighting(
                mac="0011.2233.4455",
                device_id="0c52.cf92.0084",
                device_label="ber-core-01",
                port="1/7",
                vlan_id=20,
                learned_locally=True,
            )
        ],
        asked=["ber-core-01"],
    )
    text = term.find_answer(answer)
    assert "ber-core-01 port 1/7" in text
    assert "VLAN 20" in text
    assert "asked: ber-core-01" in text


def test_find_says_when_it_found_nothing() -> None:
    answer = Answer(reference="nowhere", asked=["ber-core-01"])
    assert "not found" in term.find_answer(answer)


def test_runs_names_the_latest() -> None:
    text = term.runs(
        [
            RunInfo(run_id="a", started=""),
            RunInfo(run_id="b", started="", trigger="scheduled", label="nightly"),
        ],
        "plans",
    )
    assert text.endswith("latest: b")
    assert "no runs" in term.runs([], "plans")


def test_the_panel_says_what_each_service_is() -> None:
    """0025: an I-SID number alone sends you back to the switch to find out what it is."""
    device = Device(
        id="a",
        name="gx-11-s72-p1",
        status=Status.READ,
        isids=(20040, 30100, 16777001),
        services=[
            Service(isid=20040, kind="CVLAN", name="ISID-20040", vlan_id=40, ports=("1/4",)),
            Service(isid=30100, kind="ELAN", name="ISID-30100", mlts=(20,)),
            Service(isid=16777001, kind="ELAN", name="FAN-ISID"),
        ],
    )
    plan = Plan(run=RunInfo(run_id=RUN_ID, started=""), devices={"a": device})
    geometry = arrange(plan.devices, place(plan.devices))
    page = html.render(plan, geometry, title="t", placement=place(plan.devices))
    assert "Services" in page
    assert "VLAN 40" in page
    assert "MLT 20" in page

    detail = term.device_detail(plan, device)
    assert "services" in detail
    assert "20040" in detail
    assert "nothing attached here" in detail


# ---------------------------------------------------------------------- layers


def test_a_layer_says_only_what_belongs_to_it() -> None:
    """Same box, four different second lines - that is what a layer is (0015)."""
    device = Device(
        id="a",
        name="gx-11-s72-p1",
        status=Status.READ,
        role=Role.BEB,
        model="5520-24T",
        release="9.0.1.0",
        serial="SIM9",
        nickname="0.11.72",
        area="49.0001",
        isids=(20010, 20020),
        ports=[Port(name="1/1", oper_up=True), Port(name="1/2", oper_up=False)],
        vrfs=[Vrf(name="GlobalRouter", prefix_count=8), Vrf(name="blue", prefix_count=2)],
    )
    said = {layer.key: layers.node_lines(layer, device) for layer in LAYERS}
    assert said["physical"] == ["gx-11-s72-p1", "5520-24T", "1/2 ports up"]
    assert said["fabric"] == ["gx-11-s72-p1", "0.11.72 49.0001", "2 I-SIDs"]
    assert said["routing"] == ["gx-11-s72-p1", "GlobalRouter, blue", "10 routes"]
    assert said["inventory"] == ["gx-11-s72-p1", "5520-24T", "9.0.1.0 SIM9"]


def test_a_device_with_no_isids_says_what_it_is_instead() -> None:
    bare = Device(id="a", name="core", status=Status.READ, role=Role.BCB)
    assert layers.node_lines(LAYERS[1], bare) == ["core", "backbone core"]
    edge = Device(id="b", name="edge", status=Status.READ, role=Role.BEB)
    assert layers.node_lines(LAYERS[1], edge)[-1] == "backbone edge"
    other = Device(id="c", name="rtr", status=Status.READ, role=Role.ROUTER)
    assert layers.node_lines(LAYERS[1], other)[-1] == str(Role.ROUTER)


def test_a_box_nobody_read_says_so_on_every_layer() -> None:
    """0005: one honest line, on whichever layer you happen to be looking at."""
    guessed = Device(id="a", name="ham-edge-01", status=Status.UNREACHABLE, vendor="Extreme")
    for layer in LAYERS:
        assert layers.node_lines(layer, guessed) == ["ham-edge-01", "Extreme - not read"]
    nameless = Device(id="b", name="x", status=Status.REFUSED)
    assert layers.node_lines(LAYERS[0], nameless)[-1] == f"not read ({Status.REFUSED})"


def test_an_unnamed_layer_is_a_mistake_not_a_blank_box() -> None:
    made_up = Layer(key="weather", title="Weather", hint="")
    with pytest.raises(KeyError):
        layers.node_lines(made_up, Device(id="a", name="a", status=Status.READ))
    with pytest.raises(KeyError):
        layers.layer_by_key("weather")
    assert layers.link_label(made_up, Link(a="a", b="b")) == ""


def test_the_line_says_what_the_layer_is_about() -> None:
    bundle = Link(a="a", b="b", a_port="1/1", b_port="1/2", bundle_id=10, tags=("spbm", "mlt"))
    assert layers.link_label(LAYERS[0], bundle) == "1/1 - 1/2 (MLT 10)"
    assert layers.link_label(LAYERS[1], bundle) == "spbm"
    assert layers.link_label(LAYERS[0], Link(a="a", b="b", bundle_id=10)) == "MLT 10"

    down = Link(a="a", b="b", tags=("spbm",), adjacency_state="INIT")
    assert layers.link_label(LAYERS[1], down) == "spbm init"

    many = Link(a="a", b="b", vrfs=("red", "green", "blue"))
    assert layers.link_label(LAYERS[2], many) == "red, green…"


def test_a_line_nobody_confirmed_is_drawn_as_a_guess() -> None:
    """Dashed means "this is a hint, not a fact", and the plan says which."""
    assert layers.link_style(Link(a="a", b="b", sources=(Source.ISIS,))) == ("#1f4e79", False)
    assert layers.link_style(Link(a="a", b="b", sources=(Source.VIST,))) == ("#7030a0", False)
    assert layers.link_style(Link(a="a", b="b", sources=(Source.LLDP,))) == ("#404040", False)
    assert layers.link_style(Link(a="a", b="b"))[1] is True


def test_a_speed_reads_the_way_an_engineer_says_it() -> None:
    assert layers.speed_word(10000) == "10G"
    assert layers.speed_word(2500) == "2500M"
    assert layers.speed_word(None) == ""


def test_every_layer_has_a_name_and_can_be_found_by_its_key() -> None:
    for layer in LAYERS:
        assert layers.layer_by_key(layer.key) is layer
