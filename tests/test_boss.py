"""The BOSS platform, against fabric-weft's real ERS work captures (0031).

`ers-7.9-work` is five commands of production ERS output - the evidence
switch-migrator's BOSS path has been built on since September 2026, moved into
fabric-weft so netmapper can replay it here (decision 0010: netmapper owns no
command output).

Half of these tests are about what is NOT on the plan. An ERS has no SPB system
id, no nickname, no I-SID and no VRF, and a platform that quietly filled any of
those in would be lying on every access switch in the estate - so each one is
asserted empty on purpose.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from conftest import Estate, Refused, Replay

from netmapper.collect import Discovery
from netmapper.model import Device, Role, Source, Status
from netmapper.platforms import identify
from netmapper.platforms.boss import PLATFORM, port_key
from netmapper.scope import Options

ERS = "ers-7.9-work"

OpenCapture = Callable[[str], Replay]
BuildEstate = Callable[..., Estate]


@pytest.fixture
def ers(replay: OpenCapture) -> Replay:
    return replay(ERS)


def read(runner: Replay, *, device_id: str = "seed") -> Device:
    device = Device(id=device_id)
    return PLATFORM.collect(runner, device, deep=False).device


# ------------------------------------------------------------------- recognition


@pytest.mark.parametrize(
    "banner",
    [
        "sysDescr: Ethernet Routing Switch 5952GTS HW:02 FW:6.6.5.6 SW:v7.6.9.012",
        "Ethernet Routing Switch 4850GTS-PWR+",
    ],
)
def test_identifies_an_ers(banner: str) -> None:
    assert PLATFORM.identifies(banner)


@pytest.mark.parametrize(
    "banner",
    [
        "SysDescr     : 5520-24T-FabricEngine (9.4.0.0)",
        "VOSS 8.10.9.0",
        "Junos: 21.4R3-S4.9",
        # a Juniper EX calls itself an Ethernet Switch in its LLDP description,
        # which is why BANNER_WORDS is the long phrase and not 'ethernet switch'
        "Juniper Networks, Inc. ex4300-24p Ethernet Switch, kernel JUNOS 14.1",
    ],
)
def test_does_not_identify_another_family(banner: str) -> None:
    assert not PLATFORM.identifies(banner)


def test_the_estate_picks_boss_for_an_ers_banner() -> None:
    """Registered where Fabric Engine is, and ahead of nothing it could shadow."""
    platform = identify("sysDescr: Ethernet Routing Switch 5952GTS HW:02 SW:v7.6.9.012")
    assert platform is not None
    assert platform.key == "boss"


# ---------------------------------------------------------------------- identity


def test_identity_comes_from_sys_info(ers: Replay) -> None:
    device = read(ers)
    assert device.name == "old-acc-01"
    assert device.model == "Ethernet Routing Switch 5952GTS"
    assert device.release == "v7.6.9.012"
    assert device.uptime == "48d 03h17"
    assert device.platform == "boss"
    assert device.vendor == "Extreme Networks"
    assert device.status is Status.READ


def test_an_ers_is_an_access_switch_outside_the_fabric(ers: Replay) -> None:
    device = read(ers)
    assert device.role is Role.ACCESS
    assert not device.in_fabric


def test_what_an_ers_cannot_know_is_left_empty(ers: Replay) -> None:
    """The whole point of 0031: an ERS has none of this, and a plan that shows
    it blank is correct. Filling any of it in would be a guess on 150 nodes."""
    device = read(ers)
    assert device.system_id == ""
    assert device.nickname == ""
    assert device.area == ""
    assert device.isids == ()
    assert device.services == []
    assert device.vrfs == []
    assert device.serial == ""
    assert device.base_mac == ""


def test_the_address_we_dialled_stays_the_management_address(ers: Replay) -> None:
    """No command here prints an IP interface, so nothing can overwrite it."""
    device = Device(id="seed", mgmt_address="10.99.0.50")
    PLATFORM.collect(ers, device, deep=False)
    assert device.mgmt_address == "10.99.0.50"
    assert device.other_addresses == ()


# ------------------------------------------------------------------------- ports


def test_ports_carry_state_speed_and_bundle(ers: Replay) -> None:
    device = read(ers)
    uplink = device.port("49")
    assert uplink is not None
    assert (uplink.admin_up, uplink.oper_up) == (True, True)
    assert uplink.speed_mbps == 10000
    assert uplink.mlt_id == 1


def test_a_down_port_has_no_speed_rather_than_zero(ers: Replay) -> None:
    """BOSS leaves every column after ADMIN blank on a port that is down."""
    down = read(ers).port("2")
    assert down is not None
    assert (down.admin_up, down.oper_up) == (True, False)
    assert down.speed_mbps is None


def test_an_administratively_disabled_port_says_so(ers: Replay) -> None:
    disabled = read(ers).port("3")
    assert disabled is not None
    assert disabled.admin_up is False


def test_port_descriptions_are_empty_because_the_config_is_not_read(ers: Replay) -> None:
    """The operator's port name is only in `show running-config`, which also
    prints RADIUS keys - so netmapper does not run it (0019 and the module)."""
    device = read(ers)
    assert all(port.description == "" for port in device.ports)
    assert all(port.media == "" for port in device.ports)
    assert "show running-config" not in ers.commands


def test_ports_are_in_switch_order(ers: Replay) -> None:
    assert [port.name for port in read(ers).ports] == ["1", "2", "3", "47", "48", "49", "50"]


def test_a_bundle_member_with_no_port_row_is_still_a_port(ers: Replay) -> None:
    """47 and 48 are members of MLT 6 and are not in this `show interfaces`
    capture. A member the port table did not mention is still a port in a
    bundle, and dropping it would make the bundle look half-configured."""
    device = read(ers)
    member = device.port("47")
    assert member is not None
    assert member.mlt_id == 6
    assert member.oper_up is None


def test_port_key_sorts_numerically_within_a_box_or_a_stack() -> None:
    """A standalone ERS numbers its ports '7', a stack numbers them '2/7', and
    no one switch does both - so what matters is that each form sorts the way
    the switch prints it rather than alphabetically."""
    assert sorted(["10", "2", "49"], key=port_key) == ["2", "10", "49"]
    assert sorted(["2/1", "1/10", "1/2"], key=port_key) == ["1/2", "1/10", "2/1"]


# ----------------------------------------------------------------------- bundles


def test_bundles_keep_their_name_members_and_state(ers: Replay) -> None:
    bundles = {bundle.mlt_id: bundle for bundle in read(ers).bundles}
    assert bundles[1].name == "UPLINK MLT"
    assert bundles[1].members == ("49", "50")
    assert bundles[6].name == "IST"
    assert bundles[6].members == ("47", "48")


def test_an_mlt_with_no_members_is_still_drawn(ers: Replay) -> None:
    """A bundle configured with no legs is a leftover or a link that never came
    up. Both are worth seeing, so neither is filtered out here."""
    bundles = {bundle.mlt_id: bundle for bundle in read(ers).bundles}
    assert bundles[2].members == ()
    assert bundles[3].members == ()
    assert sorted(bundles) == [1, 2, 3, 6]


def test_no_bundle_claims_to_be_split_because_nothing_read_says_so(ers: Replay) -> None:
    """`show smlt` and `show lacp` have no capture behind them (0010), so smlt
    is false everywhere and lacp_up is unknown - not 'no'."""
    device = read(ers)
    assert all(bundle.smlt is False for bundle in device.bundles)
    assert all(bundle.lacp_up is None for bundle in device.bundles)


# ------------------------------------------------------------------------ claims


def test_lldp_is_the_only_link_source_and_names_the_far_end(ers: Replay) -> None:
    collected = PLATFORM.collect(ers, Device(id="seed"), deep=False)
    lldp = [claim for claim in collected.claims if claim.source is Source.LLDP]
    assert [(claim.local_port, claim.remote_name, claim.remote_mac) for claim in lldp] == [
        ("49", "dvr-01", "b0:ad:aa:41:b4:df"),
        ("50", "dvr-02", "b0:ad:aa:41:c2:aa"),
    ]
    assert all(claim.remote_port.startswith("b0:ad:aa") for claim in lldp)
    assert all(claim.remote_capabilities == "rB / rB" for claim in lldp)


def test_an_lldp_link_carries_the_bundle_its_port_is_in(ers: Replay) -> None:
    """Both uplinks are legs of MLT 1. Without this the plan would draw two
    unrelated links where there is one bundle."""
    collected = PLATFORM.collect(ers, Device(id="seed"), deep=False)
    lldp = [claim for claim in collected.claims if claim.source is Source.LLDP]
    assert {claim.bundle_id for claim in lldp} == {1}
    assert all(claim.speed_mbps == 10000 for claim in lldp)


def test_the_ist_peer_is_claimed_as_a_pairing(ers: Replay) -> None:
    """Tagged `vist` although an ERS IST is a cable, not a fabric tunnel: the
    tag is what makes `collect` set both switches as each other's partner."""
    collected = PLATFORM.collect(ers, Device(id="seed"), deep=False)
    pairing = [claim for claim in collected.claims if claim.source is Source.VIST]
    assert [(claim.remote_address, claim.tags) for claim in pairing] == [
        ("192.168.255.1", ("vist",))
    ]


def test_every_claim_identifies_something(ers: Replay) -> None:
    collected = PLATFORM.collect(ers, Device(id="seed"), deep=False)
    assert collected.claims
    assert all(claim.identifies_anything() for claim in collected.claims)


def test_an_ers_is_never_a_fabric_member(ers: Replay) -> None:
    collected = PLATFORM.collect(ers, Device(id="seed"), deep=True)
    assert collected.fabric_members == []


# ------------------------------------------------------- read-only, and modest


def test_five_commands_and_every_one_is_a_show(ers: Replay) -> None:
    PLATFORM.collect(ers, Device(id="seed"), deep=True)
    assert ers.commands == [
        "show sys-info",
        "show interfaces",
        "show mlt",
        "show lldp neighbor",
        "show ist",
    ]
    assert all(command.startswith("show ") for command in ers.commands)


def test_a_deep_session_costs_no_extra_command(ers: Replay) -> None:
    """There is no fabric-wide table on an ERS, so `deep` asks for nothing more."""
    PLATFORM.collect(ers, Device(id="seed"), deep=True)
    shallow = Replay(directory=ers.directory, name=ERS)
    PLATFORM.collect(shallow, Device(id="seed"), deep=False)
    assert shallow.commands == ers.commands


def test_the_volatile_tables_are_never_asked_for(ers: Replay) -> None:
    """0022: a MAC table from this morning is worse than none, and `find` reads
    it live. 0007: ARP is thousands of end devices that are on no layer."""
    PLATFORM.collect(ers, Device(id="seed"), deep=True)
    assert not [command for command in ers.commands if "mac" in command or "arp" in command]


# ------------------------------------------------------- a half-answering switch


def test_a_switch_that_refuses_a_command_is_still_read(replay: OpenCapture) -> None:
    """A capture folder with no `show ist` answers `Refused` for it, which is
    what an older BOSS build does with a command it does not have."""

    class Partial(Replay):
        def run(self, command: str) -> str:
            if command == "show ist":
                self.commands.append(command)
                raise Refused("no such command")
            return super().run(command)

    runner = replay(ERS)
    partial = Partial(directory=runner.directory, name=ERS)
    collected = PLATFORM.collect(partial, Device(id="10.0.0.9"), deep=False)
    assert collected.device.status is Status.READ
    assert collected.device.ports
    assert any("show ist" in problem for problem in collected.device.problems)
    assert not [claim for claim in collected.claims if claim.source is Source.VIST]


def test_a_switch_with_no_ist_is_not_a_problem(replay: OpenCapture) -> None:
    """Most ERS switches are not in a pair. An empty answer is an answer, and a
    plan full of 'no IST table' is a plan nobody reads (0005)."""

    class NoIst(Replay):
        def run(self, command: str) -> str:
            return "" if command == "show ist" else super().run(command)

    runner = replay(ERS)
    device = read(NoIst(directory=runner.directory, name=ERS))
    assert not [problem for problem in device.problems if "show ist" in problem]


# --------------------------------------------------------- the whole way through


def test_an_ers_seed_is_discovered_through_the_estate(estate: BuildEstate) -> None:
    """Registration, end to end: `collect` probes with `show sys-info`, picks
    BOSS out of `PLATFORMS` from the banner, collects, and the neighbours the
    ERS named are on the plan as 0005 nodes it could not read.

    The two neighbours are an ERS's `SysCap: rB / rB`, which is a switch - a
    router-capable bridge. netmapper read that as neither for a long time and so
    never crawled through an ERS's neighbours at all (0036). They are dialled
    now, and in this estate nothing answers at their names.
    """
    seed = "10.0.0.9"
    plan = Discovery(estate({seed: ERS}), options=Options(workers=1)).run(seed)
    switch = plan.devices[seed]
    assert switch.platform == "boss"
    assert switch.status is Status.READ
    assert switch.name == "old-acc-01"
    assert [port.name for port in switch.ports] == ["1", "2", "3", "47", "48", "49", "50"]
    unread = {
        device.name: device.status
        for device in plan.devices.values()
        if device.status is not Status.READ
    }
    assert unread == {"dvr-01": Status.UNREACHABLE, "dvr-02": Status.UNREACHABLE}


def test_an_ers_is_read_through_the_ers_profile_not_the_one_we_guessed(
    estate: BuildEstate,
) -> None:
    """The banner is only half of it: the driver has to be right too (0032).

    Nothing described this seed, so the first session opens as Fabric Engine -
    and `show sys-info` is a command both families answer, so one probe names
    this one. The reading itself then happens over a second session opened as
    `extreme_ers`, because the paging and the login ritual of an ERS are not
    VOSS's, and netmiko's profile is where those live.
    """
    seed = "10.0.0.9"
    dialler = estate({seed: ERS})
    plan = Discovery(dialler, options=Options(workers=1)).run(seed)
    assert plan.devices[seed].status is Status.READ
    assert dialler.profiles == [(seed, "extreme_vsp"), (seed, "extreme_ers")]


def test_the_second_login_is_dropped_rather_than_exceed_the_session_limit(
    estate: BuildEstate,
) -> None:
    """A reopen is a session and is counted as one (0028).

    With room for exactly one, the box is recognised and then left: SEEN, with a
    finding that says the limit is why, which is the same answer a run gives
    any other device it ran out of budget for. Never a session nobody asked for.
    """
    seed = "10.0.0.9"
    dialler = estate({seed: ERS})
    plan = Discovery(dialler, options=Options(workers=1, max_sessions=1)).run(seed)
    switch = plan.devices[seed]
    assert switch.status is Status.SEEN
    assert dialler.profiles == [(seed, "extreme_vsp")]
    assert any("session limit left no room" in finding.title for finding in plan.findings)


def test_a_run_that_follows_no_lldp_still_says_where_it_did_not_go(
    estate: BuildEstate,
) -> None:
    """A limit that hides what it refused is not a limit, it is a secret.

    `--no-expand` used to drop LLDP neighbours before the scope gate ran, so a
    run that followed no LLDP wrote no out-of-scope finding at all: the plan
    gave no sign there had ever been anywhere else to go. There is one limit
    now, `expand_hops`, enforced by the gate that writes down what it refused
    (0012, 0039).
    """
    seed = "10.0.0.9"
    plan = Discovery(estate({seed: ERS}), options=Options(workers=1, expand_hops=0)).run(seed)
    refusals = [f.title for f in plan.findings if f.rule == "out-of-scope"]
    assert any("follows no LLDP past the seed" in title for title in refusals)
    assert {d.name for d in plan.devices.values()} == {"old-acc-01", "dvr-01", "dvr-02"}
