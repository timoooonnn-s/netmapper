"""The Junos platform, against vendor sample output - and nothing stronger (0031).

Every capture replayed here is documentation: the `<pre>` blocks of Juniper's
own CLI reference, copied character for character into fabric-weft's
`junos-doc-derived*` fixtures with the page recorded per file. No Junos box in
this estate has been read through this code, so what these tests prove is that
netmapper maps the vendor's documented output correctly - not that it reads an
SRX correctly. The difference is the subject of netmapper's decision 0031, and
it is why the plan labels a Junos node the way it does.

The chassis-cluster sample is the useful one on purpose: `reth`, `fab`, `aenet`
member ports, forty pseudo-interfaces and two reserved loopback units are
exactly the shapes that would turn into a wrong plan if they were taken at face
value.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Estate, Refused, Replay

from netmapper.collect import Discovery, Options
from netmapper.model import Device, Role, Source, Status
from netmapper.platforms import identify
from netmapper.platforms.junos import PLATFORM, _role, port_key

DOC = "junos-doc-derived"
AE = "junos-doc-derived-ae-parents"

OpenCapture = Callable[[str], Replay]
BuildEstate = Callable[..., Estate]


@pytest.fixture
def srx(replay: OpenCapture) -> Replay:
    return replay(DOC)


def read(runner: Replay, *, device_id: str = "seed") -> Device:
    device = Device(id=device_id)
    return PLATFORM.collect(runner, device, deep=False).device


# ------------------------------------------------------------------- recognition


@pytest.mark.parametrize(
    "banner",
    [
        "Junos: 24.2I-20240219_dev_common.0.0827",
        "Juniper Networks, Inc. ex4300-24p Ethernet Switch, kernel JUNOS 14.1",
    ],
)
def test_identifies_a_junos_box(banner: str) -> None:
    assert PLATFORM.identifies(banner)


@pytest.mark.parametrize(
    "banner",
    [
        "SysDescr     : 5520-24T-FabricEngine (9.4.0.0)",
        "sysDescr: Ethernet Routing Switch 5952GTS HW:02 SW:v7.6.9.012",
    ],
)
def test_does_not_identify_an_extreme_switch(banner: str) -> None:
    assert not PLATFORM.identifies(banner)


def test_the_estate_picks_junos_for_a_juniper_description() -> None:
    """How a Junos box is recognised in practice: netmapper's probe is
    `show sys-info`, which Junos does not have, so the text that identifies one
    is usually a neighbour's LLDP system description (0031)."""
    platform = identify("Juniper Networks, Inc. srx1600 kernel JUNOS 24.2")
    assert platform is not None
    assert platform.key == "junos"


# ---------------------------------------------------------------------- identity


def test_identity_comes_from_show_version(srx: Replay) -> None:
    device = read(srx)
    assert device.name == "YYY"  # the sample's host name, as the vendor printed it
    assert device.model == "srx1600"
    assert device.release == "24.2I-20240219_dev_common.0.0827"
    assert device.platform == "junos"
    assert device.vendor == "Juniper Networks"
    assert device.status is Status.READ


def test_an_srx_is_a_router_because_it_says_it_is_an_srx(srx: Replay) -> None:
    assert read(srx).role is Role.ROUTER


@pytest.mark.parametrize(
    ("model", "role"),
    [
        ("srx1600", Role.ROUTER),
        ("mx480", Role.ROUTER),
        ("ex4300-24p", Role.ACCESS),
        ("qfx5120-48y", Role.UNKNOWN),  # a real model, but no sample proves it here
        ("", Role.UNKNOWN),
    ],
)
def test_the_role_is_read_from_the_model_and_never_guessed(model: str, role: Role) -> None:
    """The box prints what it is; netmapper reads that and stops. A product-line
    letter nothing here has evidence for stays UNKNOWN."""
    assert _role(model) is role


def test_what_a_junos_box_cannot_know_is_left_empty(srx: Replay) -> None:
    device = read(srx)
    assert device.system_id == ""
    assert device.nickname == ""
    assert device.area == ""
    assert device.isids == ()
    assert device.services == []
    assert device.vrfs == []  # `show route` is not run; see the module docstring
    assert device.serial == ""
    assert device.base_mac == ""
    assert device.bundles == []  # a Bundle is an MLT number; an aggregate is a name


def test_an_lldp_description_is_not_overwritten_by_the_login(srx: Replay) -> None:
    """`show version` prints no sysDescr-like line, so what a neighbour said
    about this box is the best description there is and it is kept."""
    device = Device(id="seed", description="Juniper Networks, Inc. srx1600")
    PLATFORM.collect(srx, device, deep=False)
    assert device.description == "Juniper Networks, Inc. srx1600"


# ------------------------------------------------------------------------- ports


def test_only_real_sockets_become_ports(srx: Replay) -> None:
    """The sample lists 85 interfaces. `dsc`, `gre`, `ipip`, `irb`, `lsi`,
    `mtun`, `pimd`, `tap`, `vtep`, `lo0`, `st0` and the aggregates are not
    cables anybody can trace, and a physical layer full of them is unreadable.
    """
    names = [port.name for port in read(srx).ports]
    assert "ge-0/0/0" in names
    assert "xe-7/2/1" in names
    for pseudo in ("dsc", "gre", "ipip", "irb", "lsi", "mtun", "pimd", "tap", "vtep", "lo0"):
        assert pseudo not in names
    for aggregate in ("reth0", "reth1", "fab0", "fab1", "ae0", "st0"):
        assert aggregate not in names


def test_a_logical_unit_is_not_a_port(srx: Replay) -> None:
    """Junos prints `ge-0/0/1` and `ge-0/0/1.0` as separate rows. One is a
    socket, the other is a configuration on it."""
    names = [port.name for port in read(srx).ports]
    assert "ge-0/0/1" in names
    assert "ge-0/0/1.0" not in names


def test_the_management_ports_are_ports(srx: Replay) -> None:
    """`fxp0` and `em0` are sockets on the chassis, and the sample shows an LLDP
    neighbour on `fxp0` - so leaving them out would hang a link off nothing."""
    names = [port.name for port in read(srx).ports]
    assert "fxp0" in names
    assert "em0" in names


def test_ports_carry_the_state_the_command_prints_and_nothing_more(srx: Replay) -> None:
    device = read(srx)
    down = device.port("ge-0/0/0")
    up = device.port("ge-0/0/1")
    assert down is not None
    assert up is not None
    assert (down.admin_up, down.oper_up) == (True, False)
    assert (up.admin_up, up.oper_up) == (True, True)
    # terse prints no speed, no media, no MAC and no description
    assert all(port.speed_mbps is None for port in device.ports)
    assert all(port.media == "" and port.description == "" for port in device.ports)


def test_ports_are_in_slot_order(srx: Replay) -> None:
    names = [port.name for port in read(srx).ports if name_is_slotted(port.name)]
    assert names.index("ge-0/0/2") < names.index("ge-0/0/13")
    assert names.index("ge-0/0/15") < names.index("ge-7/0/0")


def name_is_slotted(name: str) -> bool:
    return "/" in name


def test_port_key_sorts_numerically() -> None:
    assert sorted(["ge-0/0/10", "ge-0/0/2", "ge-7/0/0"], key=port_key) == [
        "ge-0/0/2",
        "ge-0/0/10",
        "ge-7/0/0",
    ]


# --------------------------------------------------------------------- addresses


def test_the_addresses_of_the_box_come_from_the_logical_units(srx: Replay) -> None:
    device = read(srx)
    assert "111.1.1.1" in device.other_addresses  # reth0.0
    assert "112.1.1.1" in device.other_addresses  # reth1.0
    assert "10.157.75.73" in device.other_addresses  # fxp0.0
    assert "10.255.75.73" in device.other_addresses  # lo0.0, the router id


def test_a_loopback_address_is_never_an_address_of_this_box(srx: Replay) -> None:
    """Every Junos box has 127.0.0.1 on lo0.0. One of them claiming it would
    make every next hop of 127.0.0.1 in the estate resolve to that one."""
    assert "127.0.0.1" not in read(srx).other_addresses


def test_the_reserved_loopback_units_are_left_out(srx: Replay) -> None:
    """lo0.16384 and lo0.16385 are Junos's own. Their addresses include
    `10.0.0.1` and `10.0.0.16`, which are perfectly plausible addresses of
    something else in a real network - so claiming them would invent links."""
    addresses = read(srx).other_addresses
    assert "128.0.0.1" not in addresses
    assert "10.0.0.1" not in addresses
    assert "10.0.0.16" not in addresses


def test_only_ip_families_are_addresses(srx: Replay) -> None:
    """`iso` prints a NET address and `tnp` an internal id in the same column.
    Neither is something that routes."""
    addresses = read(srx).other_addresses
    assert not [address for address in addresses if address.startswith("47.0005")]
    assert not [address for address in addresses if address.startswith("0x")]


def test_the_address_we_dialled_stays_the_management_address(srx: Replay) -> None:
    device = Device(id="seed", mgmt_address="10.157.75.73")
    PLATFORM.collect(srx, device, deep=False)
    assert device.mgmt_address == "10.157.75.73"
    assert "10.157.75.73" not in device.other_addresses


# ------------------------------------------------------------------------ claims


def test_lldp_is_the_only_link_source(srx: Replay) -> None:
    collected = PLATFORM.collect(srx, Device(id="seed"), deep=False)
    assert {claim.source for claim in collected.claims} == {Source.LLDP}
    assert [
        (claim.local_port, claim.remote_name, claim.remote_mac, claim.remote_port)
        for claim in collected.claims
    ] == [
        ("fxp0", "x2-sw35", "78:fe:3d:ee:4e:00", "151"),
        ("xe-0/0/0", "sitara", "a8:d0:e5:50:26:c0", "512"),
        ("xe-0/0/1", "sitara", "a8:d0:e5:50:26:c0", "513"),
    ]


def test_a_neighbour_on_a_logical_unit_lands_on_the_physical_port(
    replay: OpenCapture,
) -> None:
    """Junos reports the neighbour on `xe-3/0/4.0`; the plan's physical layer
    has `xe-3/0/4`. Without stripping the unit the link would hang off a port
    the device does not list."""
    collected = PLATFORM.collect(replay(AE), Device(id="seed"), deep=False)
    assert [claim.local_port for claim in collected.claims][:2] == ["xe-3/0/4", "xe-3/0/5"]
    assert all(claim.remote_name == "host.jnpr.net" for claim in collected.claims)


def test_every_claim_identifies_something(srx: Replay) -> None:
    collected = PLATFORM.collect(srx, Device(id="seed"), deep=False)
    assert collected.claims
    assert all(claim.identifies_anything() for claim in collected.claims)


def test_a_junos_box_is_never_a_fabric_member(srx: Replay) -> None:
    collected = PLATFORM.collect(srx, Device(id="seed"), deep=True)
    assert collected.fabric_members == []


# ------------------------------------------------------- read-only, and modest


def test_three_commands_and_every_one_is_a_show(srx: Replay) -> None:
    PLATFORM.collect(srx, Device(id="seed"), deep=True)
    assert srx.commands == ["show version", "show interfaces terse", "show lldp neighbors"]
    assert all(command.startswith("show ") for command in srx.commands)


def test_the_routing_table_is_never_asked_for(srx: Replay) -> None:
    """A plain `show route` on an SRX with a BGP feed is tens of thousands of
    prefixes, and the parser for it would be the least proven code in the tool
    (0031). The routing layer simply has nothing from a Junos node."""
    PLATFORM.collect(srx, Device(id="seed"), deep=True)
    assert "show route" not in srx.commands
    assert not [command for command in srx.commands if command.startswith("show route")]


def test_a_box_that_refuses_a_command_is_still_read(replay: OpenCapture) -> None:
    """Junos answers a command it does not have with `error: syntax error`, and
    the session layer turns that into a raised error (fabric-weft 0031). One
    refused command must not cost the whole device."""

    class Partial(Replay):
        def run(self, command: str) -> str:
            if command == "show lldp neighbors":
                self.commands.append(command)
                raise Refused("error: syntax error, expecting <command>")
            return super().run(command)

    runner = replay(DOC)
    collected = PLATFORM.collect(
        Partial(directory=runner.directory, name=DOC), Device(id="10.0.0.1"), deep=False
    )
    assert collected.device.status is Status.READ
    assert collected.device.ports
    assert collected.device.model == "srx1600"
    assert collected.claims == []
    assert any("show lldp neighbors" in problem for problem in collected.device.problems)


# --------------------------------------------------------- the gap this leaves


def test_a_junos_box_is_not_discovered_by_the_sys_info_probe(estate: BuildEstate) -> None:
    """The limitation decision 0031 records, pinned so nobody has to find it twice.

    `collect` opens every session with the Fabric Engine profile and probes with
    `show sys-info`, which is not a Junos command. So a Junos box reached by
    discovery answers the probe with an error, no platform recognises itself in
    it, and the device lands on the plan as unread with the reason on it - which
    is 0005 behaving correctly over a gap that is `collect`'s and `dial`'s to
    close, not this platform's.
    """
    seed = "10.0.0.1"
    dialler = estate({seed: DOC})
    plan = Discovery(dialler, options=Options(workers=1)).run(seed)
    device = plan.devices[seed]
    assert device.status is Status.FAILED
    assert device.platform == ""
    assert dialler.commands_to(seed) == ["show sys-info"]
    assert any("show sys-info" in problem for problem in device.problems)


def test_the_platform_itself_reads_the_box_once_it_is_handed_a_session(srx: Replay) -> None:
    """The other half of the sentence above: given the session, everything works.
    What is missing is the route to it, not the reading of it."""
    collected = PLATFORM.collect(srx, Device(id="10.0.0.1"), deep=False)
    assert collected.device.status is Status.READ
    assert collected.device.model == "srx1600"
    assert collected.claims
