"""Discovery: one seed in, one `Plan` out - the four stages of DESIGN section 3.

The shape of this module follows decision 0006. A Fabric Connect network is not
crawled hop by hop: the seed's own IS-IS database names **every** member of the
fabric in the first session, so by the time anything is dialled netmapper
already knows what it is looking for. What is left is a breadth-first expansion
over LLDP for everything attached to the fabric that is not in it.

Two rules keep it honest.

*Nothing is dialled that is not plainly network gear.* A fabric member is ours
by definition (same credentials, 0006). Everything else is dialled only if it
told LLDP it is a bridge or a router - so a phone or a printer that speaks LLDP
is a node on the plan and never a login attempt.

*Claims are resolved once, at the end.* A platform reports what a device said
without resolving anything (`platforms.base`); this module holds every claim
until every device has been read, then turns the ones that point at a device it
knows into links. A hint that points nowhere stays off the plan (0005).

What this module does **not** do: open sessions. `Dialler` is the whole of its
transport contract, and the implementation of it comes from the session layer
(0020), which is also what makes a run replayable from captures in the tests.
"""

from __future__ import annotations

import re
import threading
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from . import oui
from .model import (
    Device,
    Evidence,
    Finding,
    Link,
    Plan,
    RunInfo,
    Source,
    Status,
    normalize_mac,
    short_name,
)
from .names import DialRules, RoleRules
from .platforms import PLATFORMS
from .platforms.base import Claim, Collected, FabricMember, Platform, Runner
from .platforms.fabric_engine import KEY as FABRIC_ENGINE
from .site import SiteRules

# LLDP capabilities worth a login attempt: a bridge or a router. The strings are
# what VOSS prints - `Br / Rt`, `Br / Br` - lower-cased and split on non-letters.
# What LLDP capability fields mean, in the two notations this estate speaks.
# Words first (VOSS: `Br / Rt`), then single letters for anything short that is
# not a word (BOSS: `rB / rB`, Cisco's legend: B bridge, R router, T telephone,
# W WLAN AP, P repeater, S station, C DOCSIS, O other, H host).
CAPABILITY_WORDS = {
    "br": "bridge",
    "bridge": "bridge",
    "switch": "bridge",
    "rt": "router",
    "rtr": "router",
    "router": "router",
    "telephone": "telephone",
    "phone": "telephone",
    "station": "station",
    "host": "station",
    "wlan": "wlan",
    "ap": "wlan",
    "repeater": "repeater",
    "docsis": "docsis",
    "other": "other",
}
CAPABILITY_LETTERS = {
    "b": "bridge",
    "r": "router",
    "t": "telephone",
    "s": "station",
    "h": "station",
    "w": "wlan",
    "p": "repeater",
    "c": "docsis",
    "o": "other",
}
# Worth a login: it routes or it bridges.
GEAR_CAPABILITIES = frozenset({"bridge", "router"})
# Not infrastructure, whatever else it also claims to be: on no layer (0007),
# and `find` is what answers where they are plugged in (0022).
ENDPOINT_CAPABILITIES = frozenset({"telephone", "station", "wlan", "docsis"})


class DialFailed(Exception):
    """No session. `refused` is a bad login; anything else is a box that is down.

    The distinction is the whole reason netmapper pings before it dials (0002):
    "unreachable" and "my credentials were rejected" are different problems and
    the plan says which one it was (`Status`).
    """

    def __init__(self, host: str, reason: str, *, refused: bool = False) -> None:
        super().__init__(f"{host}: {reason}")
        self.host = host
        self.reason = reason
        self.refused = refused


class Dialler(Protocol):
    """How netmapper gets a read-only session. Implemented by the session layer.

    `reachable` is ICMP and nothing more: it is what separates a device that is
    off from one that answered and refused us.
    """

    def reachable(self, host: str) -> bool: ...

    def open(self, host: str, *, device_type: str = "") -> Runner: ...


@dataclass
class Options:
    """The knobs discovery has. `config` builds this; the defaults are the estate.

    The two defaults worth knowing: four sessions at a time, not the ten to
    twenty a tool like this reaches for, and no unattended runs - netmapper runs
    as a person, under their own credentials, and 150 logins from one host in
    forty seconds is what reconnaissance looks like to a SOC (0021). A sweep
    that takes four minutes costs nothing worth having.
    """

    workers: int = 4  # sessions at once; a bounded pool, never one per device
    pace: float = 0.0  # seconds each session waits before it opens (0021)
    # A guard against a runaway crawl, not a target: 150+ nodes is the plan
    # (0012), so 200 leaves room for an estate that grew without leaving room
    # for a crawl that got loose. It counts sessions, not nodes - a roster of a
    # thousand members costs nothing to know about, and logging in to a thousand
    # boxes is a different matter (0028).
    max_sessions: int = 200
    expand: bool = True  # follow LLDP beyond the fabric
    # How far past the seed the LLDP crawl may wander, in hops. The fabric is
    # not subject to it: its members are named by the roster from one login, so
    # reading all of them is bounded and known in advance (0006). Everything
    # else is a walk into a network nobody measured, which is the one way a run
    # can take all afternoon, so it stops close by unless told otherwise (0028).
    expand_hops: int = 2
    # Read Fabric Engine and nothing else: the family netmapper is sure of
    # (0011). A device LLDP calls something else is never dialled; one that
    # turns out to be something else is left after the banner, before any
    # command runs (0028).
    fabric_engine_only: bool = False
    oui_file: str | None = None  # a local IEEE file, if one is configured (0005)
    # Keep every VRF's prefixes rather than a count (0027). Off, because it
    # is the one option that changes the size of an artifact by an order of
    # magnitude; it changes no command and costs no extra second.
    keep_routes: bool = False

    # Read the seed, then stop and say what a real run would do next. One
    # session, no files, no second guess about where this thing goes (0036).
    dry_run: bool = False
    # Seconds the whole run may spend opening sessions. 0 is no limit. A wall
    # clock, not a device count: "it will not be in your network longer than
    # five minutes" is the sentence a change board wants (0036).
    budget_seconds: float = 0.0
    # Draw the phones and printers LLDP mentions as nodes of their own. Off,
    # because an estate has thousands of them, they are on no layer (0007) and
    # they are what `find` answers live (0022). What is kept either way is a
    # count per port (`Port.endpoints`).
    with_endpoints: bool = False
    # Log in to the fabric members the roster names, as opposed to drawing them
    # from the roster alone. Off is one login for a whole fabric's names and
    # nicknames, which is a map of where you are for the price of one session.
    read_fabric: bool = True
    # Narrow the run to the site the seed turns out to be at, once it has been
    # read. `sites` cannot say that up front: the seed is often an address, and
    # a site comes from a name (0036).
    seed_site_only: bool = False

    # Scope. Empty means everything; a device outside it is on the plan from
    # what its neighbours said and is never dialled. Hitting a limit is a
    # finding, never a silent stop (0012).
    max_hops: int | None = None  # hops from the seed
    areas: tuple[str, ...] = ()  # SPB areas to read
    sites: tuple[str, ...] = ()  # site labels to read, as `site` resolves them
    site_rules: SiteRules = field(default_factory=SiteRules)
    # Host names this run may and may not log in to (0034). The only scope gate
    # that also binds the fabric: a hop limit is a guess about how far is too
    # far, and this is somebody stating which boxes are not ours to touch.
    dial_rules: DialRules = field(default_factory=DialRules)
    # What a name says a device is (0034). Discovery reads these for one
    # decision only: a box whose name is a switch here is network gear even if
    # its LLDP said nothing about being one, so it is a node and not an
    # endpoint. The plan's own classification is `cli`'s, after the run.
    role_rules: RoleRules = field(default_factory=RoleRules)

    @property
    def reach(self) -> int:
        """How far the LLDP crawl really goes, which is the tighter of the two.

        The two hop limits are not independent and this is where that stops
        being a surprise: `--depth 3` with the default `--expand-hops 2` reads
        no further than `--expand-hops 2` alone (0036).
        """
        if self.max_hops is None:
            return self.expand_hops
        return min(self.expand_hops, self.max_hops)


@dataclass(frozen=True)
class Candidate:
    """A device a run would open a session to next, and why it would.

    What `--dry-run` reports. The whole point is that it is produced by the
    same code that decides who gets dialled - a preview assembled by a second
    implementation would be a preview that lies (0036).
    """

    label: str
    address: str
    hops: int
    why: str  # "a fabric member" | "LLDP calls it a bridge or a router"
    role: str = ""  # what its name suggests, if anything (0034)
    platform: str = ""  # what a neighbour's description suggests, if anything


@dataclass
class _Memo:
    """A session that answers a repeated command from memory.

    Discovery probes the box to pick the platform, and the platform runs the
    same identity command again as the first of its own steps. Caching makes
    that one round trip instead of two without either side knowing about the
    other. A reopened session gets a fresh memo, which is the point: the
    answers from the wrong profile are not carried over (0032).
    """

    runner: Runner
    name: str = ""
    answers: dict[str, str] = field(default_factory=dict)
    closed: bool = False

    def __post_init__(self) -> None:
        self.name = self.runner.name

    def run(self, command: str) -> str:
        if command not in self.answers:
            self.answers[command] = self.runner.run(command)
        return self.answers[command]

    def close(self) -> None:
        # Closed twice when a reopen is refused by the session limit, and a
        # transport asked to hang up twice is entitled to object.
        if not self.closed:
            self.closed = True
            self.runner.close()


@dataclass
class Index:
    """Every handle a claim might name, pointing at the device it belongs to.

    Resolution is by descending certainty: a system id is the fabric's own
    identifier, a MAC is a box, an address can be moved between boxes, and a
    host name is a string somebody typed. A name that two devices answer to
    resolves to neither - guessing there is how a plan grows a link that does
    not exist.
    """

    devices: list[Device] = field(default_factory=list)
    _by_system_id: dict[str, Device] = field(default_factory=dict)
    _by_mac: dict[str, Device] = field(default_factory=dict)
    _by_address: dict[str, Device] = field(default_factory=dict)
    _by_name: dict[str, Device] = field(default_factory=dict)
    _ambiguous_names: set[str] = field(default_factory=set)

    def add(self, device: Device) -> Device:
        """Register a device and every handle it currently has. Idempotent, and
        called again after a device is read, when it knows more about itself.
        """
        if device not in self.devices:
            self.devices.append(device)
        if device.system_id:
            self._by_system_id.setdefault(device.system_id, device)
        if device.base_mac:
            self._by_mac.setdefault(device.base_mac, device)
        for address in device.addresses:
            if address:
                self._by_address.setdefault(address, device)
        name = short_name(device.name)
        if name:
            known = self._by_name.setdefault(name, device)
            if known is not device:
                self._ambiguous_names.add(name)
        return device

    def by_system_id(self, system_id: str) -> Device | None:
        return self._by_system_id.get(system_id) if system_id else None

    def by_name(self, name: str) -> Device | None:
        key = short_name(name)
        if not key or key in self._ambiguous_names:
            return None
        return self._by_name.get(key)

    def by_id(self, device_id: str) -> Device | None:
        return next((device for device in self.devices if device.id == device_id), None)

    def resolve(self, claim: Claim) -> Device | None:
        """The device a claim names, by the strongest handle it gave."""
        mac = normalize_mac(claim.remote_mac)
        return (
            self.by_system_id(claim.remote_system_id)
            or (self._by_mac.get(mac) if mac else None)
            or (self._by_address.get(claim.remote_address) if claim.remote_address else None)
            or self.by_name(claim.remote_name)
        )


@dataclass
class _Reported:
    """One claim and the device that made it.

    The device, not its id: a device is re-keyed when it turns out to have a
    system id, and a claim must not be left pointing at the name it had before.
    """

    by: Device
    claim: Claim


class Discovery:
    """One run. Hold one, call `run` once; the state here is that run's state."""

    def __init__(
        self,
        dialler: Dialler,
        *,
        platforms: Sequence[Platform] = PLATFORMS,
        options: Options | None = None,
        progress: Callable[[str], None] | None = None,
        ask: Callable[[int, Sequence[Device], float], bool] | None = None,
    ) -> None:
        self.dialler = dialler
        self.platforms = tuple(platforms)
        self.options = options or Options()
        # Asked before every wave but the first, when there is somebody to ask:
        # the wave number, who is in it, and how long it is expected to take.
        # The first wave is the seed, which is the one session the person
        # typed a command to get (0036).
        self.ask = ask
        # Where to say what the run is doing. A sweep of an estate is minutes of
        # silence otherwise, and silence is indistinguishable from a hang (0028).
        self.progress = progress
        self.index = Index()
        self.reports: list[_Reported] = []
        self.roster: dict[str, FabricMember] = {}
        self.sessions = 0
        self._dialable: set[int] = set()  # id() of devices LLDP called network gear
        self._hops: dict[int, int] = {}  # id() of device -> hops from the seed
        # id() of device -> the device that led us to it. Only for `--through`,
        # which is a question about the path to a device rather than about the
        # device (0034). The seed has no parent, and nothing else gets a second
        # one: the first device to name something is the way we got there.
        self._found_by: dict[int, Device] = {}
        # Sessions are counted from worker threads when a wrong profile costs a
        # second login, so the counter needs a lock around it (0032).
        self._lock = threading.Lock()
        self._out_of_scope: dict[str, list[str]] = {}  # why -> device labels
        # Wall clock, for the time budget and the estimate a wave is announced
        # with. `monotonic`, because a run must not care what NTP does to the
        # clock halfway through it.
        self._began = 0.0
        self._seconds: list[float] = []  # how long each session took, in order
        self._done = 0  # sessions finished, for the per-device progress line
        self._expected = 0  # sessions in flight plus finished, for the same
        self.candidates: list[Candidate] = []  # what a dry run would do next
        self.stopped = ""  # why the run ended early, if it did

    # ------------------------------------------------------------------- the run

    def run(self, seed: str, run: RunInfo | None = None) -> Plan:
        info = run or RunInfo(
            run_id=datetime.now(UTC).astimezone().strftime("%Y-%m-%dT%H-%M-%S"),
            started=_now(),
            seed=seed,
        )
        info.seed = info.seed or seed

        self._began = time.monotonic()
        first = self.index.add(Device(id=seed, mgmt_address=seed))
        self._hops[id(first)] = 0
        self._waves(self._within_sessions([first]))

        read = sum(1 for device in self.index.devices if device.status is Status.READ)
        self._say(f"read {read} of {len(self.index.devices)} devices in {self.sessions} session(s)")

        devices = {device.id: device for device in self.index.devices}
        links = self._links()
        info.finished = _now()
        info.stopped = self.stopped
        info.counts = _counts(self.index.devices, links)
        return Plan(run=info, devices=devices, links=links, findings=self._findings())

    def _waves(self, wave: list[Device]) -> None:
        """Read wave after wave until there is nobody left, or somebody stops it.

        Three things end a run early and all three leave a plan behind: the time
        budget, a wave somebody declined, and ctrl-c. A long sweep that threw
        away what it had already read would be a sweep nobody dares start
        (0036).
        """
        number = 0
        while wave:
            number += 1
            # The seed is read first: a preview of what to dial is made of what
            # the seed said, so there is no preview to give until it has spoken.
            if self.options.dry_run and number > 1:
                self._preview(wave)
                return
            if not self._agreed(number, wave):
                return
            self.sessions += len(wave)
            self._expected = self.sessions
            self._say(
                f"wave {number}: {len(wave)} to read, {self.sessions} session(s) used"
                f"{self._estimate(len(wave))}"
            )
            try:
                for device, collected in self._read_wave(wave):
                    self._absorb(device, collected)
            except KeyboardInterrupt:
                self._stop("it was interrupted", f"wave {number} was interrupted")
                return
            if self._out_of_time():
                self._stop(
                    f"its {_duration(self.options.budget_seconds)} time budget ran out",
                    "the time budget ran out",
                )
                return
            wave = self._within_sessions(self._next_wave())

    def _preview(self, wave: Sequence[Device]) -> None:
        """What a real run would do next, from the code that would do it (0036)."""
        self.candidates = [
            Candidate(
                label=device.label,
                address=_host_of(device),
                hops=self._hops.get(id(device), 0),
                why=(
                    "a fabric member"
                    if device.system_id in self.roster
                    else "LLDP calls it a bridge or a router"
                ),
                role=_guessed_role(self.options, device),
                platform=device.platform or _described_as(self.platforms, device),
            )
            for device in wave
        ]
        self._stop("it was a dry run", "")

    def _agreed(self, number: int, wave: Sequence[Device]) -> bool:
        """Ask before opening a wave's worth of sessions, if anybody is asking.

        The hook is a callback rather than a prompt in here, because discovery
        does no I/O: the command line owns the keyboard, and a run nobody is
        watching - a pipe, a test - is never left waiting on one (0036).
        """
        if self.ask is None or number == 1:
            return True
        if self.ask(number, wave, self._seconds_for(len(wave))):
            return True
        self._stop(f"wave {number} was declined", "the run was stopped here")
        return False

    def _stop(self, why: str, note: str) -> None:
        self.stopped = why
        if note:
            self._say(f"stopping: {note}")

    def _out_of_time(self) -> bool:
        budget = self.options.budget_seconds
        return bool(budget) and (time.monotonic() - self._began) >= budget

    def _seconds_for(self, sessions: int) -> float:
        """How long `sessions` more will take, from how long the last ones did.

        The seed's own session is the sample everything else is estimated from,
        which is rough and is the honest amount of rough: it is one real session
        to these devices, over this link, with these credentials.
        """
        if not self._seconds:
            return 0.0
        each = sum(self._seconds) / len(self._seconds)
        workers = max(1, min(self.options.workers, sessions))
        return (sessions / workers) * (each + self.options.pace)

    def _estimate(self, sessions: int) -> str:
        seconds = self._seconds_for(sessions)
        return f", about {_duration(seconds)}" if seconds >= 30 else ""

    def _findings(self) -> list[Finding]:
        return [*self._stopped_findings(), *self._scope_findings()]

    def _stopped_findings(self) -> list[Finding]:
        """A plan that is not the whole picture says so on itself, not in a log."""
        if not self.stopped or self.options.dry_run:
            return []
        return [
            Finding(
                rule="run-stopped",
                severity="warning",
                title=f"this plan is incomplete: {self.stopped}",
                evidence=(
                    f"{self.sessions} session(s) opened, "
                    f"{sum(1 for d in self.index.devices if d.status is Status.SEEN)} "
                    "device(s) left unread"
                ),
                advice="Run it again to finish, or widen the budget. Nothing here is wrong - "
                "there is less of it than there would have been.",
            )
        ]

    def _say(self, line: str) -> None:
        if self.progress is not None:
            self.progress(line)

    def _read_wave(self, wave: Sequence[Device]) -> list[tuple[Device, Collected | None]]:
        """Read a whole wave at once, bounded. Sessions are the slow part of a run.

        The pool only reads; everything that changes the run's state happens back
        here in order, so a run is reproducible whatever order the sessions
        finished in (0019 wants an identical layout run to run).
        """
        if len(wave) == 1:
            return [(wave[0], self._read(wave[0]))]
        workers = max(1, min(self.options.workers, len(wave)))
        with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="netmapper") as pool:
            return list(zip(wave, pool.map(self._read, wave), strict=True))

    def _read(self, device: Device) -> Collected | None:
        """One session, timed, start to finish.

        Never raises: a device that cannot be read is a node with a reason on it
        (0005), not the end of the run. The timing is what the next wave's
        estimate is made of, and what the progress line reports.
        """
        if self._out_of_time():
            self._note_scope("the time budget ran out before its turn", device)
            return None
        began = time.monotonic()
        try:
            return self._session(device)
        finally:
            self._finished(device, time.monotonic() - began)

    def _finished(self, device: Device, seconds: float) -> None:
        """One line per device, as it finishes. A silent sweep looks like a hang.

        Under the lock because the pool calls this from several threads at once,
        and two half-written lines are worse than none (0028).
        """
        with self._lock:
            self._seconds.append(seconds)
            self._done += 1
            width = len(str(self._expected))
            self._say(
                f"[{self._done:>{width}}/{self._expected}] {device.label}  "
                f"{device.status} {seconds:.1f}s"
            )

    def _session(self, device: Device) -> Collected | None:
        opened_as = self._profile_for(device)
        runner = self._dial(device, opened_as)
        if runner is None:
            return None
        deep = not self.roster  # the fabric-wide tables, until one session gives them
        try:
            platform = self._identify(runner, device, opened_as)
            if self.options.fabric_engine_only and (
                platform is None or platform.key != FABRIC_ENGINE
            ):
                what = platform.key if platform is not None else "not a platform we know"
                self._note_scope(f"it is {what}, and this run reads Fabric Engine only", device)
                return None
            if platform is None:
                device.status = Status.FAILED
                return None
            if platform.netmiko_device_type != opened_as.netmiko_device_type:
                reopened = self._reopen(device, platform, runner)
                if reopened is None:
                    return None
                runner = reopened
            return platform.collect(runner, device, deep=deep, keep_routes=self.options.keep_routes)
        except Exception as exc:  # one device must never end the run
            device.status = Status.FAILED
            device.problems.append(f"collection failed: {exc}")
            return None
        finally:
            runner.close()

    def _profile_for(self, device: Device) -> Platform:
        """Which platform to open the session as, before anything has answered.

        Free information only: the platform a previous session or a previous run
        already established, else the LLDP system description a neighbour gave
        us about this box, else Fabric Engine - which `platforms.PLATFORMS`
        puts first because it is the family this tool is for and the one it
        knows best (0031).

        Guessing from an address or a host name is deliberately not here. A
        naming convention is somebody's habit, and a wrong profile costs a
        second login to find out (0032).

        `--fabric-engine-only` short-circuits all of it: that run opens Fabric
        Engine sessions and no others, whatever a neighbour said (0028).
        """
        if self.options.fabric_engine_only:
            return self._fabric_engine()
        if device.platform:
            for platform in self.platforms:
                if platform.key == device.platform:
                    return platform
        if device.description:
            for platform in self.platforms:
                if platform.identifies(device.description):
                    return platform
        return self.platforms[0]

    def _fabric_engine(self) -> Platform:
        """The Fabric Engine platform, or the first one a test handed us."""
        for platform in self.platforms:
            if platform.key == FABRIC_ENGINE:
                return platform
        return self.platforms[0]

    def _reopen(self, device: Device, platform: Platform, old: Runner) -> Runner | None:
        """The second login, when the profile we opened with was the wrong one.

        The commands a platform runs are only half of reading it: the driver,
        the paging command and whether there is an `enable` at all belong to the
        profile the session was opened with, and those are wrong for an ERS or a
        Junos box opened as VOSS. So a box that turns out to be something else
        gets exactly one more session, counted against the same budget as any
        other, and never a third (0032).
        """
        old.close()
        with self._lock:
            if self.sessions >= self.options.max_sessions:
                self._note_scope(
                    f"it is a {platform.key} device and the session limit left no room "
                    "to open it again with the right profile",
                    device,
                )
                return None
            self.sessions += 1
        self._say(f"{device.label}: reopening as {platform.key}")
        return self._dial(device, platform)

    def _dial(self, device: Device, platform: Platform) -> Runner | None:
        """Ping, then log in, with `platform`'s netmiko profile.

        Which of the two failed is what the plan shows.
        """
        host = _host_of(device)
        if not host:
            device.problems.append("no address or name to dial")
            return None
        if not self.dialler.reachable(host):
            device.status = Status.UNREACHABLE
            return None
        # It answered ICMP, so whatever happens next, that much is known.
        device.evidence.append(Evidence(source=Source.PING, detail=f"answers at {host}"))
        if self.options.pace:
            # Deliberate slowness. With `workers` workers this opens at most
            # `workers / pace` sessions a second (0021).
            time.sleep(self.options.pace)
        try:
            return _Memo(self.dialler.open(host, device_type=platform.netmiko_device_type))
        except DialFailed as exc:
            # Not UNREACHABLE: it answered the ping a moment ago, so "nothing is
            # there" is the one thing this is not. Either the login was refused,
            # or something between ICMP and a CLI prompt failed - and the
            # device's problems say which.
            device.status = Status.REFUSED if exc.refused else Status.FAILED
            device.problems.append(str(exc))
        except Exception as exc:  # the transport may raise anything at all
            device.status = Status.FAILED
            device.problems.append(f"{host}: {exc}")
        return None

    def _identify(self, runner: Runner, device: Device, opened_as: Platform) -> Platform | None:
        """Which platform this is, from what it says about itself.

        The profile's own probe first, then the other platforms' probes in the
        same session. `show sys-info` is not a Junos command and `show version`
        is not how a VOSS box introduces itself, so one probe per family is the
        price of recognising a box nobody described in advance - and a command
        in a session that is already open is the cheap half of this (0032).

        A probe's answer is offered to every platform, not just the one whose
        probe it is: an ERS introduces itself in `show sys-info` as well.
        """
        # In Fabric Engine-only mode the box is read as Fabric Engine or not at
        # all, so the other families' probes would be two round trips spent on
        # a device this run is going to decline anyway.
        order = [opened_as]
        if not self.options.fabric_engine_only:
            order += [platform for platform in self.platforms if platform is not opened_as]

        asked: list[str] = []
        for platform in order:
            if platform.probe in asked:
                continue
            asked.append(platform.probe)
            try:
                answer = runner.run(platform.probe)
            except Exception as exc:  # an unknown box may not have the command
                device.problems.append(f"{platform.probe}: {exc}")
                continue
            for candidate in self.platforms:
                if candidate.identifies(answer):
                    return candidate
        device.problems.append(f"platform not recognised from {', '.join(asked)}")
        return None

    # --------------------------------------------------------------- what it gave

    def _narrow_to_seed_site(self, seed: Device) -> None:
        """`--scope site`: stay where the seed turned out to be (0036).

        It cannot be a flag value because a site comes from a name and the seed
        is usually an address: nobody knows which site this is until the box has
        said what it is called.
        """
        if not self.options.seed_site_only or self.options.sites:
            return
        site = self.options.site_rules.resolve(seed)
        self.options.sites = (site,)
        self._say(f"the seed is at {site}; this run stays there")

    def _absorb(self, device: Device, collected: Collected | None) -> None:
        """Fold one session's result into the run, in the order sessions finished.

        Re-keying happens here: a device dialled by address turns out to have a
        system id, which is what it will still be called next year when its
        management address has changed (`model.Device`).
        """
        if device.system_id and device.id != device.system_id:
            device.id = device.system_id
        self.index.add(device)
        if self._hops.get(id(device)) == 0:
            self._narrow_to_seed_site(device)
        if collected is None:
            return

        for member in collected.fabric_members:
            self.roster.setdefault(member.system_id, member)
            self._fabric_node(member, reported_by=device)

        for claim in collected.claims:
            self.reports.append(_Reported(by=device, claim=claim))
            self._seen_node(claim, reported_by=device)

    def _fabric_node(self, member: FabricMember, *, reported_by: Device) -> None:
        """A fabric member netmapper has not read yet: a node, from the database.

        It is named, nicknamed and placed in its area before anything is dialled -
        which is the point of reading the LSDB at all (0006).

        What it does **not** get is a hop count. The roster names every member
        of the fabric from one login, and says nothing whatever about how far
        away any of them is: calling them all one hop out is what made
        `--depth 1` read two hundred switches (0037). Distance comes from an
        adjacency or an LLDP neighbour, or it stays unknown.
        """
        known = self.index.by_system_id(member.system_id)
        if known is None:
            known = self.index.add(
                Device(
                    id=member.system_id,
                    name=member.host_name,
                    system_id=member.system_id,
                    nickname=member.nickname,
                    area=member.area,
                )
            )
        self._found_by.setdefault(id(known), reported_by)
        if known.status is Status.SEEN:
            known.name = known.name or member.host_name
            known.nickname = known.nickname or member.nickname
            known.area = known.area or member.area
            known.evidence.append(
                Evidence(
                    source=Source.ISIS,
                    reported_by=reported_by.id,
                    detail=f"in the IS-IS database as {member.host_name or member.system_id}",
                )
            )

    def _seen_node(self, claim: Claim, *, reported_by: Device) -> None:
        """A device a neighbour described. Carries what was said and who said it.

        Only LLDP makes a node here. A next hop or a MAC behind a bundle names
        something that may well be a device netmapper reads later on its own, and
        inventing a node for it would double it (0005 wants the evidence, not a
        guess).
        """
        if claim.source is not Source.LLDP:
            # An adjacency makes no node - the roster already named every
            # member (0006) - but it is the strongest statement there is that
            # two boxes are cabled together, so it settles distance (0037).
            if claim.source is Source.ISIS:
                adjacent = self.index.resolve(claim)
                if adjacent is not None:
                    self._place(adjacent, reported_by)
            return
        known = self.index.resolve(claim)
        if known is None and not self._is_gear(claim):
            self._count_endpoint(claim, reported_by)
            return
        if known is None:
            known = self.index.add(
                Device(
                    id=_claim_id(claim),
                    name=claim.remote_name,
                    mgmt_address=claim.remote_address,
                    base_mac=normalize_mac(claim.remote_mac),
                    description=claim.remote_description,
                    vendor=oui.lookup(claim.remote_mac, self.options.oui_file).vendor,
                )
            )
        self._place(known, reported_by)
        if _is_network_gear(claim.remote_capabilities):
            self._dialable.add(id(known))
        if known.status is Status.SEEN:
            known.name = known.name or claim.remote_name
            known.mgmt_address = known.mgmt_address or claim.remote_address
            known.base_mac = known.base_mac or normalize_mac(claim.remote_mac)
            known.description = known.description or claim.remote_description
            known.evidence.append(
                Evidence(
                    source=Source.LLDP,
                    reported_by=reported_by.id,
                    on_port=claim.local_port,
                    detail=claim.remote_description or claim.remote_capabilities,
                )
            )
            self.index.add(known)  # it may have gained an address or a MAC

    def _is_gear(self, claim: Claim) -> bool:
        """Is what this claim describes network gear, or is it somebody's phone?

        A node unless LLDP positively says otherwise: a phone, a station, an
        access point. Silence is not an endpoint - half the switches in an
        estate send no capabilities at all, and a map that drops them is worse
        than a map with a few printers on it (0005). What is dropped becomes a
        count on the port it was seen on (0007, 0022, 0036).
        """
        if self.options.with_endpoints or not _is_endpoint(claim.remote_capabilities):
            return True
        # It called itself a phone, a station or an access point. The one thing
        # that overrules that is the operator's own naming standard (0034).
        return bool(self.options.role_rules.guess(claim.remote_name))

    def _count_endpoint(self, claim: Claim, reported_by: Device) -> None:
        """One more thing on that port, and nothing about what it is.

        A count is the whole of what the snapshot keeps: an estate has thousands
        of these, they are on no layer (0007), and what is plugged in where is
        `netmapper find`'s to answer live off the switch (0022, 0036).
        """
        port = reported_by.port(claim.local_port)
        if port is not None:
            port.endpoints += 1

    def _next_wave(self) -> list[Device]:
        """Who to dial next: fabric members, and LLDP neighbours that are gear.

        Everything else is stage 4 - recorded, never expanded into (0006).
        """
        return [
            device
            for device in self.index.devices
            if device.status is Status.SEEN and self._worth_dialling(device) and _host_of(device)
        ]

    def _within_sessions(self, wave: list[Device]) -> list[Device]:
        """Trim a wave to the session cap, leaving the rest of it `SEEN`."""
        room = max(0, self.options.max_sessions - self.sessions)
        for device in wave[room:]:
            self._note_scope("the session limit was reached", device)
        return wave[:room]

    def _worth_dialling(self, device: Device) -> bool:
        """Is this device ours to read, and is it inside the scope we were given?

        A fabric member is ours by definition (0006), subject to `--depth` like
        everything else (0037). Anything else needs LLDP to have called it a
        bridge or a router, and expansion to be on.
        """
        if not (device.system_id in self.roster or (self.options.expand and self._gear(device))):
            return False
        return self._in_scope(device)

    def _gear(self, device: Device) -> bool:
        return id(device) in self._dialable

    def _in_scope(self, device: Device) -> bool:
        """The scope gates, cheapest and most certain first.

        A fabric member is exempt from `--expand-hops`, which bounds the LLDP
        crawl: the roster names every member from one login, so reading the
        fabric is bounded whatever its diameter (0006, 0028). It is exempt from
        nothing else - not `--depth` (0037), and not the name gates, which are
        somebody writing down which boxes are not ours to touch (0034).
        """
        options = self.options
        hops = self._hops.get(id(device))

        for refusal in (
            self._name_gate(device, hops),
            self._hop_gate(device, hops),
        ):
            if refusal:
                return self._note_scope(refusal, device)
        if options.areas and device.area and device.area not in options.areas:
            return self._note_scope(f"it is in area {device.area}", device)
        if options.sites:
            site = options.site_rules.resolve(device)
            if site not in options.sites:
                return self._note_scope(f"it is at site {site}", device)
        return True

    def _name_gate(self, device: Device, hops: int | None) -> str:
        """What `[dial]` and `--through` say about this device, if anything (0034).

        The seed is not gated: it is what somebody typed, and every path runs
        through it. Everything else is somewhere the crawl decided to go.
        """
        if hops == 0:
            return ""
        rules = self.options.dial_rules
        return rules.refusal(device.name or _host_of(device)) or rules.gatekept(
            self._path_to(device)
        )

    def _hop_gate(self, device: Device, hops: int | None) -> str:
        """How far out this device is, against the limits that bound a run.

        `--depth` counts cabling from the seed and binds everything, the fabric
        included. A fabric member stays exempt from `--expand-hops`, which is
        about how far to crawl on LLDP and not about the fabric at all - that
        is what 0006 meant and all it meant (0037).
        """
        options = self.options
        if hops is None:
            return self._unplaced_gate(device)
        if options.max_hops is not None and hops > options.max_hops:
            return f"it is more than {options.max_hops} hop(s) out"
        if device.system_id in self.roster:
            return ""
        if hops > options.reach:
            return f"it is {options.reach} hop(s) past the seed, outside the fabric"
        if options.fabric_engine_only and not self._looks_fabric_engine(device):
            return (
                "LLDP does not call it a Fabric Engine switch, and this run "
                "reads Fabric Engine only"
            )
        return ""

    def _unplaced_gate(self, device: Device) -> str:
        """Nothing read has stood next to this device, so nobody knows how far.

        Only the IS-IS roster names these, and reading them is the fabric's own
        decision to make: with no `--depth` the whole fabric is the point of the
        tool (0006), and with one, "I do not know how far" is further than the
        operator asked for (0037).
        """
        if device.system_id not in self.roster:
            return "nothing said how far out it is"
        if not self.options.read_fabric:
            return "this run reads the fabric's roster without logging in to it"
        if self.options.max_hops is not None:
            return (
                f"the roster names it, but nothing within {self.options.max_hops} "
                "hop(s) of the seed is next to it"
            )
        return ""

    def _place(self, device: Device, reported_by: Device) -> None:
        """How far out this device is, and who led us to it. Written once.

        Once, because both answers are about the first time netmapper heard of
        a device: the hop count is the shortest way to it that we know, and the
        path `--through` asks about is the way we actually got there. A device
        the whole estate reports would otherwise end up as deep, and as
        downstream, as the last switch to mention it - including the seed,
        which its own neighbours report straight back at us.
        """
        if id(device) in self._hops:
            return
        self._hops[id(device)] = self._hops.get(id(reported_by), 0) + 1
        self._found_by[id(device)] = reported_by

    def _path_to(self, device: Device) -> list[str]:
        """The names from this device back towards the seed, the seed left out.

        Bounded by the number of devices known, which is the only thing that
        could go wrong here: parents are written once, so the chain is a tree
        and the walk cannot loop.
        """
        path: list[str] = []
        walk = device
        for _ in range(len(self.index.devices) + 1):
            parent = self._found_by.get(id(walk))
            if parent is None:  # the seed itself: on every path, so never a gate
                break
            path.append(walk.name or _host_of(walk))
            walk = parent
        return path

    def _looks_fabric_engine(self, device: Device) -> bool:
        """Does what a neighbour said about this box sound like Fabric Engine?

        Empty means "no idea", which is a yes: LLDP descriptions are optional
        and a box that gave none is not a box to skip on a guess. The banner
        settles it after the login, before any other command runs.
        """
        if not device.description:
            return True
        return any(
            platform.key == FABRIC_ENGINE and platform.identifies(device.description)
            for platform in self.platforms
        )

    def _note_scope(self, why: str, device: Device) -> bool:
        """Remember a device the scope kept us out of. Always returns False."""
        labels = self._out_of_scope.setdefault(why, [])
        if device.label not in labels:
            labels.append(device.label)
        return False

    def _scope_findings(self) -> list[Finding]:
        """Scope is a flag, not a cap: what it left out is on the plan (0012)."""
        return [
            Finding(
                rule="out-of-scope",
                severity="info",
                title=f"{len(labels)} device(s) were not read because {why}",
                devices=(),
                evidence=", ".join(sorted(labels)[:12]),
                advice="They are on the plan from what their neighbours said about them.",
            )
            for why, labels in sorted(self._out_of_scope.items())
        ]

    # ------------------------------------------------------------------ the links

    def _links(self) -> list[Link]:
        """Every claim that points at a device netmapper knows, as links.

        Order matters once: a claim that names the far end's port pins the
        geometry, so those are placed first and a claim that only names the far
        end (an IS-IS adjacency, a vIST) then joins the link that is already
        there instead of starting a parallel one.
        """
        links: list[Link] = []
        ordered = sorted(self.reports, key=lambda r: (not r.claim.remote_port, _order(r)))
        for report in ordered:
            target = self.index.resolve(report.claim)
            if target is None or target is report.by:
                continue
            _absorb_link(links, report.by, target, report.claim)
        for link in links:
            link.sources = tuple(sorted(set(link.sources), key=lambda s: -s.confidence))
            link.reported_by = tuple(sorted(set(link.reported_by)))
            link.tags = tuple(sorted(set(link.tags)))
            link.vrfs = tuple(sorted(set(link.vrfs)))
        links.sort(key=lambda link: (link.a, link.a_port, link.b, link.b_port))
        self._pair_vists(links)
        return links

    def _pair_vists(self, links: Sequence[Link]) -> None:
        """A vIST link makes both ends each other's partner (the fabric layer)."""
        for link in links:
            if "vist" not in link.tags:
                continue
            for device_id, peer_id in ((link.a, link.b), (link.b, link.a)):
                device = self.index.by_id(device_id)
                if device is not None and not device.vist_peer:
                    device.vist_peer = peer_id


# ----------------------------------------------------------------------- helpers


def _absorb_link(links: list[Link], source: Device, target: Device, claim: Claim) -> None:
    """Put one claim onto the link it belongs to, creating it if there is none."""
    a, b = sorted((source.id, target.id))
    reversed_ends = a != source.id
    a_port = claim.remote_port if reversed_ends else claim.local_port
    b_port = claim.local_port if reversed_ends else claim.remote_port

    link = next(
        (
            candidate
            for candidate in links
            if candidate.ends() == frozenset((a, b))
            and _fits(candidate.a_port, a_port)
            and _fits(candidate.b_port, b_port)
        ),
        None,
    )
    if link is None:
        link = Link(a=a, b=b)
        links.append(link)

    link.a_port = link.a_port or a_port
    link.b_port = link.b_port or b_port
    link.sources = (*link.sources, claim.source)
    link.reported_by = (*link.reported_by, source.id)
    link.tags = (*link.tags, *claim.tags)
    link.speed_mbps = link.speed_mbps or claim.speed_mbps
    link.adjacency_state = link.adjacency_state or claim.adjacency_state
    link.bundle_id = link.bundle_id if link.bundle_id is not None else claim.bundle_id
    if claim.vrf:
        link.vrfs = (*link.vrfs, claim.vrf)


def _fits(known: str, claimed: str) -> bool:
    """Two ports describe the same end when either is unknown or they agree."""
    return not known or not claimed or known == claimed


def _order(report: _Reported) -> tuple[float, str, str]:
    """Stable, and strongest source first, so a run is identical run to run."""
    return (-report.claim.source.confidence, report.by.id, report.claim.local_port)


def _claim_id(claim: Claim) -> str:
    """A stable id for a device nobody has logged in to.

    The MAC before the address: an unreadable box keeps its chassis MAC and may
    well get a new address from DHCP between two runs, and drift compares ids.
    """
    return (
        claim.remote_system_id
        or normalize_mac(claim.remote_mac)
        or claim.remote_address
        or short_name(claim.remote_name)
    )


def _duration(seconds: float) -> str:
    """`90` -> `1m 30s`. For a bound a person is about to agree to."""
    whole = round(seconds)
    if whole < 60:
        return f"{whole}s"
    minutes, rest = divmod(whole, 60)
    return f"{minutes}m" if not rest else f"{minutes}m {rest}s"


def _guessed_role(options: Options, device: Device) -> str:
    """What this device's name says it is, for the dry run's report (0034)."""
    guessed = options.role_rules.guess(device.name or device.mgmt_address)
    return str(guessed[0]) if guessed else ""


def _described_as(platforms: Sequence[Platform], device: Device) -> str:
    """Which family a neighbour's LLDP description sounds like, if any (0032)."""
    if not device.description:
        return ""
    return next(
        (platform.key for platform in platforms if platform.identifies(device.description)), ""
    )


def _capabilities(text: str) -> frozenset[str]:
    """What a device said it is, out of the two notations this estate uses.

    VOSS writes words: `Br / Rt`, supported on the left of the slash, enabled on
    the right. BOSS writes IEEE flag letters: `rB / rB` is router-capable and
    bridging, which is a switch - and which the old word match read as neither,
    so netmapper never crawled through an ERS's neighbours (0036 fixed this).
    Case is not load-bearing here: supported or enabled, it is a bridge.
    """
    said: set[str] = set()
    for token in re.split(r"[^a-zA-Z]+", text.lower()):
        if not token:
            continue
        if token in CAPABILITY_WORDS:
            said.add(CAPABILITY_WORDS[token])
        elif len(token) <= 3:  # a flag field: one letter per capability
            said.update(
                CAPABILITY_LETTERS[letter] for letter in token if letter in CAPABILITY_LETTERS
            )
    return frozenset(said)


def _is_network_gear(capabilities: str) -> bool:
    """Is this worth a login? Bridge or router, and nothing that says otherwise.

    A phone with a built-in switch port reports bridge **and** telephone, and it
    is a phone. Saying so costs one login per phone in an estate that has
    thousands of them, which is what 0007 is about.
    """
    said = _capabilities(capabilities)
    return bool(said & GEAR_CAPABILITIES) and not (said & ENDPOINT_CAPABILITIES)


def _is_endpoint(capabilities: str) -> bool:
    """Did it call itself a phone, a station or an access point?

    An empty answer is not a yes. LLDP capabilities are optional and plenty of
    switches send none: "no idea" keeps its node, because throwing away a
    device nobody can describe is how a map loses a switch (0005).
    """
    return bool(_capabilities(capabilities) & ENDPOINT_CAPABILITIES)


def _host_of(device: Device) -> str:
    """What to dial. The management address, else any address, else the name.

    The name last and bare: a short host name is what resolves on this estate's
    jump host, and netmapper adds no domain of its own.
    """
    return next((address for address in device.addresses if address), "") or short_name(device.name)


def _counts(devices: Iterable[Device], links: Sequence[Link]) -> dict[str, int]:
    counts = {"devices": 0, "links": len(links)}
    for device in devices:
        counts["devices"] += 1
        counts[str(device.status)] = counts.get(str(device.status), 0) + 1
    return counts


def _now() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")
