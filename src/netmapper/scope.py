"""Whether this run may log in to a device, and what it says when it may not.

Every limit netmapper has is enforced here, in one place and on purpose. There
are five, and they answer different questions:

- `--depth` counts cabling from the seed and binds everything, the fabric
  included (0037).
- `--expand-hops` bounds the LLDP crawl only. A fabric member is exempt from
  it, because one login names every member, so reading the fabric is bounded
  whatever its diameter (0006).
- `--area` and `--site` are about where a device sits.
- `[dial]`, with `--dial-only` and `--never-dial`, is about which boxes are
  anybody's to log in to at all, and it binds the fabric too (0034).

One rule covers all five: **a scope limit is a flag, not a cap** (0012). A
device a limit kept netmapper out of stays on the plan, drawn from what its
neighbours said about it, and the plan carries a finding naming the limit that
did it. So every refusal here goes through `Scope.note`, and the only bug this
code has had twice over was a limit that skipped it (0039, 0040).

The gates run cheapest and most certain first: a box the configuration forbids
is never measured against a hop count it would have failed as well.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .model import Bounds, Device, Finding, host_of
from .names import DialRules, RoleRules
from .platforms.base import FabricMember
from .site import SiteRules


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
    def bounds(self) -> Bounds:
        """This run's limits, written down for the record.

        `Discovery` stores this on the run when it finishes, which is on
        purpose: by then `--scope site` has resolved to the site the seed
        turned out to be at, so what is recorded is what the run actually did
        rather than what it was asked for in the abstract.

        One definition of what a limit is, in one place. Anything added to
        `Options` that narrows what a run may reach belongs here and in
        `Bounds.coverage`, or drift will compare two runs that did not ask the
        same question.
        """
        return Bounds(
            max_hops=self.max_hops,
            expand_hops=self.expand_hops,
            max_sessions=self.max_sessions,
            read_fabric=self.read_fabric,
            seed_site_only=self.seed_site_only,
            with_endpoints=self.with_endpoints,
            keep_routes=self.keep_routes,
            areas=tuple(self.areas),
            sites=tuple(self.sites),
            dial_only=tuple(pattern.text for pattern in self.dial_rules.only),
            dial_never=tuple(pattern.text for pattern in self.dial_rules.never),
            budget_seconds=self.budget_seconds,
            workers=self.workers,
            pace=self.pace,
        )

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


class Scope:
    """The gates, and the book-keeping they need, for one run.

    Holds a reference to the live roster rather than a copy: the fabric's
    membership arrives in the first session and the gates have to see it as it
    grows (0006).
    """

    def __init__(self, options: Options, roster: dict[str, FabricMember]) -> None:
        self.options = options
        self.roster = roster
        self.hops: dict[int, int] = {}  # id() of device -> hops from the seed
        self.gear: set[int] = set()  # id() of devices LLDP called network gear
        self._refused: dict[str, list[str]] = {}  # why -> device labels

    def restore(self, hops: dict[int, int]) -> None:
        """Hop counts worked out from a stored plan, for a resumed run (0043).

        A device whose distance is restored is one the gates can judge. One
        that is missing from this - nothing in the stored plan's links reaches
        it - stays unplaced, which `_unplaced_gate` already has an answer for.
        """
        self.hops.update(hops)

    def start_at(self, seed: Device) -> None:
        """The seed is hop zero, and the only device no gate applies to."""
        self.hops[id(seed)] = 0

    def hops_to(self, device: Device) -> int:
        """How far out, for the dry-run report. Zero when nothing placed it."""
        return self.hops.get(id(device), 0)

    def call_gear(self, device: Device) -> None:
        """LLDP called this a bridge or a router, so it is worth a login (0006)."""
        self.gear.add(id(device))

    def confine_to(self, site: str) -> None:
        """`--scope site`, once the seed has said where it is (0036, 0039)."""
        self.options.sites = (site,)

    def worth_dialling(self, device: Device) -> bool:
        """Is this device ours to read, and is it inside the scope we were given?

        A fabric member is ours by definition (0006), subject to `--depth` like
        everything else (0037). Anything else needs LLDP to have called it a
        bridge or a router.

        How far the crawl goes is **not** decided here, deliberately. There used
        to be a boolean as well as a hop count, and a device the boolean stopped
        was dropped here without a word - no out-of-scope finding, nothing on
        the plan, which is exactly what 0012 says must not happen. There is one
        limit now, `--expand-hops`, and it is enforced where every other limit
        is enforced, by the gate that writes down what it refused (0039).
        """
        if device.system_id not in self.roster and not self.called_gear(device):
            return False
        return self.allows(device)

    def called_gear(self, device: Device) -> bool:
        return id(device) in self.gear

    def allows(self, device: Device) -> bool:
        """The scope gates, cheapest and most certain first.

        A fabric member is exempt from `--expand-hops`, which bounds the LLDP
        crawl: the roster names every member from one login, so reading the
        fabric is bounded whatever its diameter (0006, 0028). It is exempt from
        nothing else - not `--depth` (0037), and not the name gates, which are
        somebody writing down which boxes are not ours to touch (0034).
        """
        options = self.options
        hops = self.hops.get(id(device))

        for refusal in (
            self._name_gate(device, hops),
            self._hop_gate(device, hops),
        ):
            if refusal:
                return self.note(refusal, device)
        if options.areas and device.area and device.area not in options.areas:
            return self.note(f"it is in area {device.area}", device)
        if options.sites:
            site = options.site_rules.resolve(device)
            if site not in options.sites:
                return self.note(f"it is at site {site}", device)
        return True

    def _name_gate(self, device: Device, hops: int | None) -> str:
        """What `[dial]` says about this device by name, if anything (0034).

        The seed is not gated: it is what somebody typed. Everything else is
        somewhere the crawl decided to go.
        """
        if hops == 0:
            return ""
        return self.options.dial_rules.refusal(device.name or host_of(device))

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
            if not options.reach:
                return "this run follows no LLDP past the seed"
            return f"it is {options.reach} hop(s) past the seed, outside the fabric"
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

    def place(self, device: Device, reported_by: Device) -> None:
        """How far out this device is. Written once, the first time we hear of it.

        Once, because the hop count is the shortest way to a device that we
        know about. A device the whole estate reports would otherwise end up as
        deep as the last switch to mention it - including the seed, which its
        own neighbours report straight back at us.
        """
        self.hops.setdefault(id(device), self.hops.get(id(reported_by), 0) + 1)

    def note(self, why: str, device: Device) -> bool:
        """Remember a device the scope kept us out of. Always returns False."""
        labels = self._refused.setdefault(why, [])
        if device.label not in labels:
            labels.append(device.label)
        return False

    def findings(self) -> list[Finding]:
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
            for why, labels in sorted(self._refused.items())
        ]
