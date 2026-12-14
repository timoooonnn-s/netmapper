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

import threading
import time
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol

from . import oui
from .claims import Reported, absorb_link, claim_id, is_endpoint, is_network_gear, order
from .model import (
    Device,
    Evidence,
    Finding,
    Link,
    Plan,
    RunInfo,
    Source,
    Status,
    host_of,
    normalize_mac,
    short_name,
)
from .platforms import PLATFORMS
from .platforms.base import Claim, Collected, FabricMember, Platform, Runner
from .scope import Candidate, Options, Scope
from .site import UNNAMED

# A continued run older than this says so on the plan: carrying on an hour
# later is the point of the feature, carrying on next week makes a plan out of
# two different days that does not look like two (0043).
STALE_AFTER = 6 * 60 * 60  # seconds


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

    def by_handle(self, text: str) -> Device | None:
        """The device something typed on a command line names: address or name.

        What a seed is, in other words. A seed is re-keyed to its system id
        once it has been read, so after a run it is no longer findable by the
        string somebody typed to reach it - but its address is still indexed.
        """
        if not text:
            return None
        return self._by_address.get(text) or self.by_name(text) or self.by_id(text)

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
        self.reports: list[Reported] = []
        self.roster: dict[str, FabricMember] = {}
        self.sessions = 0
        # Every limit this run was given, and the book-keeping they need. The
        # roster is handed over by reference: membership arrives in the first
        # session and the gates have to see it as it grows (0006).
        self.scope = Scope(self.options, self.roster)
        # Sessions are counted from worker threads when a wrong profile costs a
        # second login, so the counter needs a lock around it (0032).
        self._lock = threading.Lock()
        # Wall clock, for the time budget and the estimate a wave is announced
        # with. `monotonic`, because a run must not care what NTP does to the
        # clock halfway through it.
        self._began = 0.0
        self._seconds: list[float] = []  # how long each session took, in order
        # Counted per wave, not per run: a wrong profile costs a second login
        # inside a worker (0032), and a cumulative counter that a worker can
        # push past its own total prints `[5/4]`.
        self._done = 0  # devices finished in this wave
        self._wave_size = 0  # devices in this wave
        self.candidates: list[Candidate] = []  # what a dry run would do next
        # What a resumed run started from: empty for a fresh one (0043).
        self._prior: Plan | None = None
        self._prior_links: list[Link] = []
        self._carried: list[Device] = []  # read before this run began, not by it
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
        self.scope.start_at(first)
        self._waves(self._within_sessions([first]))
        return self._finish(info)

    def _finish(self, info: RunInfo) -> Plan:
        """The same ending for a fresh run and a resumed one."""
        read = sum(1 for device in self.index.devices if device.status is Status.READ)
        self._say(f"read {read} of {len(self.index.devices)} devices in {self.sessions} session(s)")

        devices = {device.id: device for device in self.index.devices}
        links = self._links()
        info.finished = _now()
        info.stopped = self.stopped
        info.bounds = self.options.bounds
        info.counts = _counts(self.index.devices, links)
        return Plan(run=info, devices=devices, links=links, findings=self._findings())

    def resume(self, prior: Plan, run: RunInfo | None = None) -> Plan:
        """Carry on from a stored plan instead of starting over (0043).

        A run that was stopped - by ctrl-c, by a time budget, by somebody
        declining a wave - already knows most of an estate. Reading it all
        again to get at the rest is hours of sessions for nothing, so this
        takes the stored plan as the starting state: every device that was
        read stays read and is never dialled again, and the waves pick up from
        the ones that were only ever seen.

        It opens no session to anything it already has, the seed included. The
        fabric roster and the hop counts both come back out of the stored plan
        rather than off the wire, which is what makes that possible - and what
        makes the age of the plan matter, so the run says how old it is and
        puts a finding on anything stale (0005: a reading has a date on it).

        Widening is the other half of this. `--continue --depth 4` on a plan
        that finished at 2 reads what the old limit refused and nothing else,
        because the scope gates are applied to the stored devices exactly as
        they are to new ones.
        """
        info = run or RunInfo(
            run_id=datetime.now(UTC).astimezone().strftime("%Y-%m-%dT%H-%M-%S"),
            started=_now(),
            seed=prior.run.seed,
        )
        info.seed = info.seed or prior.run.seed
        info.continued_from = prior.run.run_id

        self._began = time.monotonic()
        self._prior_links = list(prior.links)
        self._prior = prior
        # Taken now, because the plan being continued shares its Device objects
        # with this run: read one of them here and it is read over there too.
        self._carried = [d for d in prior.devices.values() if d.status is Status.READ]
        for device in prior.devices.values():
            self.index.add(device)
        self.roster.update(_roster_of(prior))
        self.scope.restore(_hops_of(prior, self.index))

        read = [d for d in self.index.devices if d.status is Status.READ]
        self._say(
            f"continuing {prior.run.run_id}: {len(read)} device(s) already read"
            f"{_aged(prior)}, {len(self.index.devices) - len(read)} seen but not read"
        )
        self._waves(self._within_sessions(self._next_wave()))
        return self._finish(info)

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
            self._wave_size, self._done = len(wave), 0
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
            if self.stopped:  # `_absorb` can end a run: see `_narrow_to_seed_site`
                return
            if self._out_of_time():
                self._stop(
                    f"its {spoken(self.options.budget_seconds)} time budget ran out",
                    "the time budget ran out",
                )
                return
            wave = self._within_sessions(self._next_wave())

    def _preview(self, wave: Sequence[Device]) -> None:
        """What a real run would do next, from the code that would do it (0036)."""
        self.candidates = [
            Candidate(
                label=device.label,
                address=host_of(device),
                hops=self.scope.hops_to(device),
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
        return f", about {spoken(seconds)}" if seconds >= 30 else ""

    def _findings(self) -> list[Finding]:
        return [*self._stopped_findings(), *self._stale_findings(), *self.scope.findings()]

    def _stale_findings(self) -> list[Finding]:
        """A continued run says how old the half of it that it did not read is.

        Carrying on an hour later is what this is for and needs no comment.
        Carrying on next week merges last week's readings with today's into one
        plan that claims to be one sweep of the estate, and nothing in the
        output would otherwise say which half is which. 0005 says a reading
        carries where it came from; this says *when* (0043).
        """
        if self._prior is None:
            return []
        age = _age_of(self._prior)
        if age is None or age < STALE_AFTER:
            return []
        return [
            Finding(
                rule="carried-over",
                severity="warning",
                title=(
                    f"{len(self._carried)} device(s) were read {spoken(age)} ago, not in this run"
                ),
                evidence=f"carried over from {self._prior.run.run_id}",
                advice="They are on the plan as they were then. Run it fresh for a plan "
                "that is all of one moment.",
            )
        ]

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
            # Not a session, so not timed and not announced: a device the
            # budget never reached is a scope note, not a line claiming it was
            # read in 0.0s.
            self.scope.note("the time budget ran out before its turn", device)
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
            width = len(str(self._wave_size))
            self._say(
                f"[{min(self._done, self._wave_size):>{width}}/{self._wave_size}] "
                f"{device.label}  {device.status} {seconds:.1f}s"
            )

    def _session(self, device: Device) -> Collected | None:
        opened_as = self._profile_for(device)
        runner = self._dial(device, opened_as)
        if runner is None:
            return None
        deep = not self.roster  # the fabric-wide tables, until one session gives them
        try:
            platform = self._identify(runner, device, opened_as)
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
        """
        if device.platform:
            for platform in self.platforms:
                if platform.key == device.platform:
                    return platform
        if device.description:
            for platform in self.platforms:
                if platform.identifies(device.description):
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
                self.scope.note(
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
        host = host_of(device)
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
        order = [opened_as, *(p for p in self.platforms if p is not opened_as)]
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

        If its name does not place it, the run stops. "Unplaced" is a bucket for
        everything whose name says nothing, not a site: scoping to it would mean
        reading every box in the estate that happens to be named oddly, which is
        not what anybody asking for one site meant (0039).
        """
        if not self.options.seed_site_only or self.options.sites:
            return
        site = self.options.site_rules.resolve(seed)
        if site == UNNAMED:
            self._stop(
                "the seed's name does not place it at a site",
                f"{seed.label} is not at any site this configuration knows. Name it with "
                "[[site]] in netmapper.toml, or say which one with --site",
            )
            return
        self.scope.confine_to(site)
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
        if self.scope.hops.get(id(device)) == 0:
            self._narrow_to_seed_site(device)
        if collected is None:
            return

        for member in collected.fabric_members:
            self.roster.setdefault(member.system_id, member)
            self._fabric_node(member, reported_by=device)

        for claim in collected.claims:
            self.reports.append(Reported(by=device, claim=claim))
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
                    self.scope.place(adjacent, reported_by)
            return
        known = self.index.resolve(claim)
        if known is None and not self._is_gear(claim):
            self._count_endpoint(claim, reported_by)
            return
        if known is None:
            known = self.index.add(
                Device(
                    id=claim_id(claim),
                    name=claim.remote_name,
                    mgmt_address=claim.remote_address,
                    base_mac=normalize_mac(claim.remote_mac),
                    description=claim.remote_description,
                    vendor=oui.lookup(claim.remote_mac, self.options.oui_file).vendor,
                )
            )
        self.scope.place(known, reported_by)
        if is_network_gear(claim.remote_capabilities):
            self.scope.call_gear(known)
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
        if self.options.with_endpoints or not is_endpoint(claim.remote_capabilities):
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
            if device.status is Status.SEEN
            and self.scope.worth_dialling(device)
            and host_of(device)
        ]

    def _within_sessions(self, wave: list[Device]) -> list[Device]:
        """Trim a wave to the session cap, leaving the rest of it `SEEN`."""
        room = max(0, self.options.max_sessions - self.sessions)
        for device in wave[room:]:
            self.scope.note("the session limit was reached", device)
        return wave[:room]

    # ------------------------------------------------------------------ the links

    def _links(self) -> list[Link]:
        """Every claim that points at a device netmapper knows, as links.

        Order matters once: a claim that names the far end's port pins the
        geometry, so those are placed first and a claim that only names the far
        end (an IS-IS adjacency, a vIST) then joins the link that is already
        there instead of starting a parallel one.
        """
        # Seeded with the links a resumed run already had: `absorb_link` folds
        # a new claim onto a link that is there rather than starting a second
        # one beside it, so a cable read twice is still one cable (0043).
        links: list[Link] = list(self._prior_links)
        ordered = sorted(self.reports, key=lambda r: (not r.claim.remote_port, order(r)))
        for report in ordered:
            target = self.index.resolve(report.claim)
            if target is None or target is report.by:
                continue
            absorb_link(links, report.by, target, report.claim)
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


def spoken(seconds: float) -> str:
    """`90` -> `1m 30s`. For a bound a person is about to agree to.

    Two units at most, largest first, because the point is to be read at a
    glance and nobody needs the seconds on a figure in days.

    Public because the command line prints the same bounds this module
    enforces, and two functions that round seconds slightly differently is how
    a run comes to promise `5m` and report `4m 60s`. It covers days because it
    also says how old a continued plan is, and `3652645m` is not an answer to
    that question (0043).
    """
    whole = round(seconds)
    if whole < 60:
        return f"{whole}s"
    if whole < 3600:
        minutes, rest = divmod(whole, 60)
        return f"{minutes}m" if not rest else f"{minutes}m {rest}s"
    if whole < 86400:
        hours, rest = divmod(whole, 3600)
        return f"{hours}h" if rest < 60 else f"{hours}h {rest // 60}m"
    days, rest = divmod(whole, 86400)
    return f"{days}d" if rest < 3600 else f"{days}d {rest // 3600}h"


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


def _roster_of(prior: Plan) -> dict[str, FabricMember]:
    """The fabric's membership, back out of a stored plan (0043).

    A member is a device with an SPB system id that IS-IS put on the plan. The
    nickname is the tell: it exists only in the link state database, so a box
    that has one was named by the fabric and not merely guessed at over LLDP.
    A device read through a Fabric Engine session is a member too - it answered
    `show isis spbm`, which is the same database.

    Taking this from the plan rather than from a fresh login is what lets a
    resume open no session it does not need. The cost is that membership is as
    old as the plan, which is why `_aged` exists.
    """
    return {
        device.system_id: FabricMember(
            system_id=device.system_id,
            host_name=device.name,
            nickname=device.nickname,
            area=device.area,
        )
        for device in prior.devices.values()
        if device.system_id and (device.nickname or _named_by_isis(device))
    }


def _named_by_isis(device: Device) -> bool:
    return any(item.source is Source.ISIS for item in device.evidence)


def _hops_of(prior: Plan, index: Index) -> dict[int, int]:
    """How far out each stored device is, breadth-first over the stored links.

    Hop counts are not in the snapshot and should not be: they are a fact about
    one run's walk, not about the network, and a number on disk that nobody can
    check is a number that goes stale silently. The links are in the snapshot,
    and the distance follows from them.

    This is the same answer a fresh run computes. `_place` writes down the
    first reporter's distance plus one, and waves are breadth-first, so the
    first device to name something is always the nearest one that could - which
    is what a breadth-first search finds. A device no link reaches keeps no
    distance at all, which is the honest answer and the one `_unplaced_gate`
    is written for (0037).
    """
    seed = index.by_handle(prior.run.seed)
    if seed is None:
        return {}
    adjacent: dict[str, list[str]] = {}
    for link in prior.links:
        adjacent.setdefault(link.a, []).append(link.b)
        adjacent.setdefault(link.b, []).append(link.a)

    hops: dict[int, int] = {}
    distance = {seed.id: 0}
    queue = deque([seed.id])
    while queue:
        here = queue.popleft()
        for there in adjacent.get(here, ()):
            if there not in distance:
                distance[there] = distance[here] + 1
                queue.append(there)
    for device_id, far in distance.items():
        device = index.by_id(device_id)
        if device is not None:
            hops[id(device)] = far
    return hops


def _age_of(prior: Plan) -> float | None:
    """Seconds since the plan being continued was read, or `None` if it will not say."""
    when = prior.run.finished or prior.run.started
    try:
        then = datetime.fromisoformat(when)
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return (datetime.now(UTC) - then).total_seconds()


def _aged(prior: Plan) -> str:
    """How old the plan being continued is, in words, or "" if it will not say."""
    age = _age_of(prior)
    return f", read {spoken(age)} ago" if age is not None else ""


def _counts(devices: Iterable[Device], links: Sequence[Link]) -> dict[str, int]:
    counts = {"devices": 0, "links": len(links)}
    for device in devices:
        counts["devices"] += 1
        counts[str(device.status)] = counts.get(str(device.status), 0) + 1
    return counts


def _now() -> str:
    return datetime.now(UTC).astimezone().isoformat(timespec="seconds")
