"""`netmapper plan | find | drift | runs | show`.

Four verbs and a detail view. `plan` is the product (0013); `find` and `drift`
are what make it worth running between audits; `runs` and `show` are how you get
at what a previous run saw.

Everything a command needs that is not on the network comes from `config`, and
the one thing that is - a session - comes from `dial`, which is an import and a
contract rather than any SSH code of netmapper's own (0020). `main` takes a
dialler, so every path through this module is testable against replayed captures
without a switch anywhere (0010).

Two rules about writing files, both from 0019. Every artifact is one file that
is complete on its own, named `plan-<site>-<stamp>.<kind>` so several can sit in
one share folder. And `--anonymize` renders from a pseudonymised copy that is
swept for leaks first: the real snapshot stays on the jump host, because drift
compares the real names (0014).
"""

from __future__ import annotations

import argparse
import getpass
import socket
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import anonymize as anonymizer
from . import commands as command_file
from . import rules
from .collect import Dialler, Discovery, spoken
from .config import Config, ConfigError, Credentials, credentials, load
from .dial import SessionLayerMissing, sessions
from .drift import compare
from .layers import LAYERS, layer_by_key
from .layout import arrange
from .locate import Locator
from .model import SEVERITY_ORDER, Device, Plan, RunInfo
from .platforms import PLATFORMS, platforms
from .render import drawio, html, svg, term
from .scope import Options
from .site import Placement, place, regroup
from .store import RunStore, StoreError

TOOL_VERSION = "0.2.0"
ALL = "all"  # the name of the artifact that holds every site at once


class CliError(Exception):
    """Something the person can fix, reported as one line and exit code 2."""


def main(argv: list[str] | None = None, *, dialler: Dialler | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    try:
        return int(args.handler(args, dialler))
    except (
        CliError,
        ConfigError,
        command_file.CommandError,
        StoreError,
        SessionLayerMissing,
    ) as exc:
        print(str(exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover - a person pressing ctrl-c
        print("stopped", file=sys.stderr)
        return 130


# ----------------------------------------------------------------- the commands


@dataclass(frozen=True)
class Scope:
    """One named way to answer "how far should this go", and what it means.

    The flags underneath it are all still there, and still win. This exists
    because there are a dozen of them, they interact, and somebody who wants
    "just around here" should not have to know which three to combine (0036).
    """

    what: str
    settings: dict[str, Any]


SCOPES: dict[str, Scope] = {
    "seed": Scope(
        "one login: the seed, with its fabric and its neighbours named but not read",
        {"max_hops": 0, "read_fabric": False},
    ),
    "fabric": Scope(
        "the fabric, read properly, and no LLDP crawl at all",
        {"expand_hops": 0},
    ),
    "site": Scope(
        "the fabric and its neighbours, but only at the site the seed turns out to be at",
        {"seed_site_only": True},
    ),
    "estate": Scope(
        "as far as the hop limits allow, which is the default",
        {},
    ),
}


def _scoped(options: Options, args: argparse.Namespace) -> Options:
    """Apply `--scope`, then let any flag the operator typed override it.

    Order matters and this is the whole of it: a preset is a starting point, and
    `--scope seed --depth 1` means depth 1. argparse cannot tell a default from
    a typed value for a store_true, so the presets only set things no flag of
    theirs can clash with.
    """
    preset = SCOPES.get(args.scope or "")
    if preset is not None:
        options = replace(options, **preset.settings)
    if args.depth is not None:
        options = replace(options, max_hops=args.depth)
    if args.expand_hops is not None:
        options = replace(options, expand_hops=max(0, args.expand_hops))
    return options


def _budget(text: str) -> float:
    """`5m` -> 300. Bare digits are seconds."""
    value = text.strip().lower()
    units = {"s": 1, "m": 60, "h": 3600}
    scale = units.get(value[-1:], 0)
    try:
        return float(value[:-1] if scale else value) * (scale or 1)
    except ValueError:
        raise CliError(f"not a length of time: {text!r} (try 90s, 5m, 1h)") from None


def _asker() -> Callable[[int, Sequence[Device], float], bool]:
    """Ask the terminal whether to open the next wave of sessions.

    `a` is there because the question is worth asking once and then being done
    with: somebody watching a sweep they trust should not have to answer it
    eleven times (0036).
    """
    everything = False

    def ask(number: int, wave: Sequence[Device], seconds: float) -> bool:
        nonlocal everything
        if everything or not sys.stdin.isatty():
            return True
        estimate = f", about {spoken(seconds)}" if seconds >= 30 else ""
        while True:
            print(
                f"  wave {number}: {len(wave)} device(s) to log in to{estimate}",
                file=sys.stderr,
            )
            answer = input("  [y]es / [a]ll the rest / [n]o / [l]ist them: ").strip().lower()
            if answer in ("l", "list"):
                for device in wave:
                    print(f"    {device.label}", file=sys.stderr)
                continue
            if answer in ("a", "all"):
                everything = True
                return True
            return answer in ("", "y", "yes")

    return ask


def _plan(args: argparse.Namespace, dialler: Dialler | None) -> int:
    config = _config(args)
    store = RunStore(args.out or config.plans)
    prior = _prior_run(args, store)
    seed = args.seed or (prior.run.seed if prior is not None else "") or config.seed
    if not seed:
        raise CliError("no seed: give one as an argument or put it in netmapper.toml")

    options = config.options(
        areas=args.area,
        only_sites=args.site,
        keep_routes=args.with_routes,
        dial_only=args.dial_only,
        never_dial=args.never_dial,
    )
    options = _scoped(options, args)
    options = replace(
        options,
        dry_run=args.dry_run,
        with_endpoints=args.with_endpoints or options.with_endpoints,
        budget_seconds=_budget(args.budget) if args.budget else options.budget_seconds,
    )
    if args.workers:
        options = replace(options, workers=args.workers)
    if args.pace:
        options = replace(options, pace=args.pace)

    catalogue = _commands(args, config)
    live, who = _session(args, dialler)

    run = RunInfo(
        run_id=store.next_run_id(),
        started="",
        seed=seed,
        ran_as=who.username if who is not None else getpass.getuser(),
        host=socket.gethostname(),
        tool_version=TOOL_VERSION,
        trigger="scheduled" if args.scheduled else "manual",
        label=args.label,
    )
    if args.with_routes:
        print(
            "keeping every prefix: no extra commands, but the snapshot will be "
            "much larger than usual - see docs/REFERENCE.md, 'the verbose snapshot'",
            file=sys.stderr,
        )
    if catalogue.source:
        print(f"commands from {catalogue.source}", file=sys.stderr)
    if prior is None:
        print(f"reading {seed} ...", file=sys.stderr)
    else:
        print(f"carrying on from {prior.run.run_id} ...", file=sys.stderr)
    print(_bounds(options), file=sys.stderr)
    discovery = Discovery(
        live,
        platforms=platforms(catalogue),
        options=options,
        progress=_progress,
        ask=_asker() if args.confirm or config.confirm else None,
    )
    plan = discovery.run(seed, run) if prior is None else discovery.resume(prior, run)
    if options.dry_run:
        print(term.dial_plan(discovery.candidates, plan.findings))
        return 0

    placement = place(plan.devices, config.sites)
    for device_id, site in placement.site_of.items():
        plan.devices[device_id].site = site
    # After the sites and before the rules: a device nobody could log in to gets
    # the role its name suggests, which is what makes the ring of switches,
    # routers and firewalls around the fabric readable instead of grey (0034).
    config.roles.classify(plan.devices.values())
    rules.annotate(plan)

    directory = store.save(plan)
    written = _write_artifacts(plan, placement, store, args)

    print(term.summary(plan, placement))
    print()
    snapshot = directory / "run.json"
    print(f"snapshot  {snapshot}{_size(snapshot)}")
    for path in written:
        print(f"written   {path}")
    return 1 if any(f.severity == "critical" for f in plan.findings) else 0


def _prior_run(args: argparse.Namespace, store: RunStore) -> Plan | None:
    """The stored plan `--continue` names, or `None` for an ordinary run (0043).

    `--continue` with no value means the latest, which is what somebody who
    has just pressed ctrl-c wants. A plan that finished is allowed too: that
    is how `--continue --depth 4` widens a run that stopped at 2, and refusing
    it would make the flag mean "only after a crash" rather than "carry on".
    """
    if args.resume is None:
        return None
    try:
        prior = store.load(args.resume or "latest")
    except StoreError as problem:
        raise CliError(str(problem)) from problem
    if args.seed and args.seed != prior.run.seed:
        raise CliError(
            f"--continue carries on from {prior.run.run_id}, whose seed was "
            f"{prior.run.seed}; drop the seed argument or start a fresh run"
        )
    return prior


def _progress(line: str) -> None:
    """Say what the run is doing, on stderr, so stdout stays the plan's own.

    An estate sweep is minutes of nothing otherwise, and nothing is what a hang
    looks like too (0028).
    """
    print(f"  {line}", file=sys.stderr)


def _bounds(options: Options) -> str:
    """What this run will and will not do, before it does it.

    Printed unasked, because "it will read my whole network for hours" is the
    reasonable fear about a tool that logs in to things, and the answer is four
    numbers the run already knows (0028).
    """
    parts = [
        f"at most {options.max_sessions} sessions",
        f"{options.workers} at a time",
    ]
    if options.pace:
        parts.append(f"{options.pace}s apart")
    if options.budget_seconds:
        parts.append(f"no new sessions after {spoken(options.budget_seconds)}")
    if options.max_hops == 0:
        # Everything below is a limit on a crawl that is not going to happen.
        parts.append(
            "the seed and nothing else: every fabric member and neighbour it names "
            "is drawn, none of them is dialled"
        )
        return "bounds: " + ", ".join(parts)
    if options.max_hops is not None:
        parts.append(f"nothing more than {options.max_hops} hop(s) out, the fabric included")
    if not options.expand_hops:
        parts.append("the fabric only, no LLDP crawl")
    else:
        parts.append(f"the LLDP crawl stops {options.reach} hop(s) out")
        # Say which of the two limits is doing the work. `--depth 3` with the
        # default `--expand-hops 2` reads no further than `--expand-hops 2`
        # alone, and somebody who typed the 3 deserves to be told (0036).
        if options.max_hops is not None and options.expand_hops < options.max_hops:
            parts.append(
                f"--depth {options.max_hops} is not the binding limit here: "
                f"--expand-hops {options.expand_hops} is"
            )
    if not options.read_fabric:
        parts.append("the fabric's roster is read, its members are not dialled")
    if options.seed_site_only:
        parts.append("the seed's own site only")
    if options.dial_rules.restricts:
        parts.append(options.dial_rules.describe())
    if options.dry_run:
        return "bounds: one session - a dry run logs in to the seed and nothing else"
    return "bounds: " + ", ".join(parts)


def _size(path: Path) -> str:
    """`  (12.4 MB)`, for a file big enough that somebody should know.

    Printed because `--with-routes` can turn a plan somebody mails into one
    they cannot (0019, 0027), and a number next to the path is how that stops
    being a surprise.
    """
    try:
        size = path.stat().st_size
    except OSError:
        return ""
    if size < 2_000_000:
        return ""
    return f"  ({size / 1_000_000:.1f} MB)"


def _find(args: argparse.Namespace, dialler: Dialler | None) -> int:
    config = _config(args)
    store = RunStore(args.out or config.plans)
    plan = store.load(args.run)

    live, _ = _session(args, dialler)
    locator = Locator(
        plan=plan,
        dialler=live,
        pace=config.pace,
        resolve_names=not args.no_dns,
        commands=_commands(args, config),
    )
    answer = locator.find(args.reference, start=args.start)
    print(term.find_answer(answer))
    return 0 if answer.found else 1


def _drift(args: argparse.Namespace, _dialler: Dialler | None) -> int:
    config = _config(args)
    store = RunStore(args.out or config.plans)
    current = store.load(args.run)
    if args.against:
        # Named explicitly, so it is compared as asked: somebody who types a run
        # id has said which two plans they mean, and this is how an incomplete or
        # a differently-scoped run is deliberately compared after all.
        previous: Plan | None = store.load(args.against)
        skipped: tuple[tuple[str, str], ...] = ()
    else:
        baseline = store.baseline_for(current)
        previous, skipped = baseline.plan, baseline.skipped
    if previous is None:
        raise CliError(_no_baseline(current, skipped))
    drift = compare(previous, current, skipped=skipped)
    print(term.drift_report(drift))
    return 1 if drift.changes else 0


def _no_baseline(current: Plan, skipped: tuple[tuple[str, str], ...]) -> str:
    """Why there is nothing to compare against, naming what was passed over.

    "There is only one run" and "there are nine runs and none of them asked
    your question" are different problems with different fixes, and the second
    one is the common one once something other than a person makes runs.
    """
    if not skipped:
        return (
            f"{current.run.run_id} is the only run there is, so there is nothing to "
            f"compare it against. Drift needs a previous plan (decision 0014)."
        )
    lines = [
        f"no earlier run can be compared against {current.run.run_id}. "
        f"Pass --against RUN to compare one anyway. What was passed over:"
    ]
    lines += [f"  {run_id}: {why}" for run_id, why in skipped]
    return "\n".join(lines)


def _commands_view(args: argparse.Namespace, _dialler: Dialler | None) -> int:
    """Print every command this run would send, as a `commands.toml` (0035).

    The whole answer to "what does this thing actually run on my switches", and
    the quickest way to own one command: dump it, keep the line, delete the
    rest.
    """
    config = _config(args)
    print(
        command_file.as_toml(command_file.defaults_of(PLATFORMS), _commands(args, config)),
        end="",
    )
    return 0


def _runs(args: argparse.Namespace, _dialler: Dialler | None) -> int:
    config = _config(args)
    store = RunStore(args.out or config.plans)
    print(term.runs([store.load_info(run_id) for run_id in store.list_runs()], str(store.base)))
    return 0


def _show(args: argparse.Namespace, _dialler: Dialler | None) -> int:
    config = _config(args)
    store = RunStore(args.out or config.plans)
    plan = store.load(args.run)
    if args.device:
        device = plan.find_device(args.device)
        if device is None:
            raise CliError(f"no device in {plan.run.run_id} matches {args.device!r}")
        print(term.device_detail(plan, device))
        return 0
    print(term.summary(plan, place(plan.devices, config.sites)))
    if plan.findings:
        print()
        print(f"{len(plan.findings)} findings, worst first")
    return 0


# -------------------------------------------------------------------- artifacts


def _anonymize(args: argparse.Namespace, _dialler: Dialler | None) -> int:
    """Pseudonymise a run that has already been taken, and keep both.

    `plan --anonymize` has to be decided before the sweep, which is the wrong
    moment: the plan worth sharing is usually one that was taken for another
    reason, days ago. This makes the shareable copy a run of its own - same
    shape, same relations, no host names, addresses, serials or sites - and
    leaves the original where it was (0038).

    The mapping back is deliberately not written anywhere. A file that turns the
    pseudonyms into the real names, kept next to the pseudonyms, is the real
    names (0019).
    """
    config = _config(args)
    store = RunStore(args.out or config.plans)
    original = store.load(args.run)

    anonymous, vault = anonymizer.anonymize(original)
    leaks = anonymizer.leaks(anonymous, vault)
    if leaks:
        raise CliError(
            "anonymising left something behind, so nothing was written:\n  " + "\n  ".join(leaks)
        )
    anonymous.run.run_id = store.next_run_id()
    placement = regroup(anonymous.devices)
    directory = store.save(anonymous)
    written = _write_artifacts(anonymous, placement, store, args)

    print(term.summary(anonymous, placement))
    print()
    print(f"from      run {original.run.run_id}")
    print(f"snapshot  {directory / 'run.json'}")
    for path in written:
        print(f"written   {path}")
    print()
    print("the mapping back to the real names was not written anywhere, by design")
    return 0


def _write_artifacts(
    plan: Plan, placement: Placement, store: RunStore, args: argparse.Namespace
) -> list[Path]:
    """The whole plan as one set of files, and one set per site if asked for.

    DESIGN section 1 says a plan is written per site, and that is right for
    carrying one site to a meeting - but it is the wrong default. The whole plan
    is the only place a link between two sites is drawn, and a dozen sites times
    two files times four SVG layers is a folder nobody opens. So `plan` writes
    the whole plan, and `--per-site` adds the per-site sets.
    """
    note = " (anonymised)" if plan.run.anonymized else ""
    written = _write_one(plan, placement, store, args, site=ALL, title=note)
    if args.per_site:
        for site in placement.sites():
            subject, subject_placement = _only(plan, placement, site)
            written.extend(
                _write_one(subject, subject_placement, store, args, site=site, title=note)
            )
    return written


def _write_one(
    plan: Plan,
    placement: Placement,
    store: RunStore,
    args: argparse.Namespace,
    *,
    site: str,
    title: str,
) -> list[Path]:
    geometry = arrange(plan.devices, placement)
    heading = f"{args.title or 'network plan'}{'' if site == ALL else f' - {site}'}"
    written: list[Path] = []

    page = store.artifact_path(plan, site, "html", args.out_dir)
    page.write_text(
        html.render(plan, geometry, title=heading + title, placement=placement),
        encoding="utf-8",
    )
    written.append(page)

    editable = store.artifact_path(plan, site, "drawio", args.out_dir)
    editable.write_text(drawio.render(plan, geometry, title=heading), encoding="utf-8")
    written.append(editable)

    if args.svg:
        for layer in LAYERS:
            path = store.artifact_path(plan, f"{site}-{layer.key}", "svg", args.out_dir)
            path.write_text(svg.render(plan, geometry, layer, title=heading), encoding="utf-8")
            written.append(path)
    return written


def _only(plan: Plan, placement: Placement, site: str) -> tuple[Plan, Placement]:
    """The part of a plan that is one site: its devices, its links, its findings."""
    groups = tuple(group for group in placement.groups if group.site == site)
    members = {device_id for group in groups for device_id in group.members}
    devices = {
        device_id: device for device_id, device in plan.devices.items() if device_id in members
    }
    links = [link for link in plan.links if link.a in members and link.b in members]
    findings = [
        finding
        for finding in plan.findings
        if not finding.devices or members & set(finding.devices)
    ]
    findings.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 9), f.rule, f.title))
    return (
        Plan(run=plan.run, devices=devices, links=links, findings=findings),
        Placement(
            site_of={k: v for k, v in placement.site_of.items() if k in members},
            groups=groups,
        ),
    )


# ------------------------------------------------------------------ the parsing


def _session(
    args: argparse.Namespace, dialler: Dialler | None
) -> tuple[Dialler, Credentials | None]:
    """The dialler to use, and who it logs in as.

    A dialler passed in is a test or a caller that has its own; otherwise the
    person at the keyboard is asked and the session layer is imported (0020).
    """
    if dialler is not None:
        return (dialler, None)
    who = _credentials(args)
    return (sessions(who.username, who.password), who)


def _config(args: argparse.Namespace) -> Config:
    return load(args.config)


def _commands(args: argparse.Namespace, config: Config) -> command_file.Catalogue:
    """The commands this run will send: the defaults, with a file folded in.

    Read once, before a session is opened, so a typo in the file is an error
    before anybody logs in to anything (0035).
    """
    return command_file.load(
        args.commands or config.commands,
        known=command_file.defaults_of(PLATFORMS),
    )


def _credentials(args: argparse.Namespace) -> Credentials:
    return credentials(args.user, ask=not args.no_prompt)


def _artifact_arguments(sub: argparse.ArgumentParser) -> None:
    """Which files a verb writes, and where. The same set for `plan` and `anonymize`."""
    sub.add_argument("--title", default="", metavar="TEXT", help="heading for the plan")
    sub.add_argument("--out-dir", type=Path, metavar="DIR", help="write the files here instead")
    sub.add_argument("--svg", action="store_true", help="also write one SVG per layer")
    sub.add_argument(
        "--per-site",
        action="store_true",
        help="also write one plan per site, as well as the whole one",
    )


def _scope_arguments(sub: argparse.ArgumentParser) -> None:
    """How far `plan` may go, and which boxes it may log in to.

    Its own function because this is the part of the command line that grew:
    four ways of saying "no further than here" and three of saying "not that
    box", and a run prints the lot back as its bounds before it opens a
    session (0028, 0034).
    """
    sub.add_argument(
        "--scope",
        choices=sorted(SCOPES),
        help="how far to go, in one word: "
        + "; ".join(f"{name} - {preset.what}" for name, preset in sorted(SCOPES.items()))
        + ". The flags below override whatever it sets",
    )
    sub.add_argument(
        "--dry-run",
        action="store_true",
        help="read the seed, then print what a real run would log in to, and stop. "
        "One session, no files written",
    )
    sub.add_argument(
        "--confirm",
        action="store_true",
        help="ask before each wave of logins: y for this one, a for all of them, "
        "n to stop and keep what has been read",
    )
    sub.add_argument(
        "--for",
        dest="budget",
        metavar="TIME",
        help="stop starting sessions after this long: 90s, 5m, 1h",
    )
    sub.add_argument(
        "--depth",
        type=int,
        metavar="N",
        help="read no further than N hops out, fabric included. 0 reads the seed and "
        "nothing else, which still names every fabric member and every neighbour",
    )
    sub.add_argument(
        "--with-endpoints",
        action="store_true",
        help="draw the phones, printers and servers LLDP mentions as devices of their "
        "own, instead of counting them on the port they were seen on",
    )
    sub.add_argument(
        "--dial-only",
        action="append",
        default=[],
        metavar="PATTERN",
        help="log in only to host names matching this (repeatable; adds to [dial] only)",
    )
    sub.add_argument(
        "--never-dial",
        action="append",
        default=[],
        metavar="PATTERN",
        help="never log in to host names matching this (repeatable; adds to [dial] never)",
    )
    sub.add_argument(
        "--expand-hops",
        type=int,
        metavar="N",
        help="how far past the seed the LLDP crawl may wander (default 2; the fabric is never cut)",
    )
    sub.add_argument(
        "--area", action="append", default=[], metavar="AREA", help="only read this SPB area"
    )
    sub.add_argument(
        "--site", action="append", default=[], metavar="SITE", help="only read this site"
    )
    sub.add_argument("--workers", type=int, metavar="N", help="sessions at a time (default 4)")
    sub.add_argument("--pace", type=float, metavar="SECONDS", help="wait before each session")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="netmapper",
        description=(
            "Network plans for Extreme Fabric Engine networks, drawn from the network "
            "itself. Read-only: only show commands, ever."
        ),
    )
    parser.add_argument("--version", action="version", version=f"netmapper {TOOL_VERSION}")
    commands = parser.add_subparsers(dest="command", required=True)

    def common(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--config", metavar="FILE", help="a netmapper.toml to read")
        sub.add_argument("--out", metavar="DIR", help="where runs are kept")
        sub.add_argument(
            "--commands",
            metavar="FILE",
            help="a commands.toml to read: what to send to each platform (default "
            "./commands.toml, else ~/.config/netmapper/commands.toml, else the built-in)",
        )

    def login(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--user", default="", metavar="NAME", help="who to log in as")
        sub.add_argument(
            "--no-prompt",
            action="store_true",
            help="fail instead of asking for a password (NETMAPPER_PASSWORD must be set)",
        )

    plan = commands.add_parser("plan", help="read the network and write a plan")
    common(plan)
    login(plan)
    plan.add_argument("seed", nargs="?", default="", help="the switch to start from")
    plan.add_argument(
        "--label",
        default="",
        metavar="TEXT",
        help='name this run, so it can be found and kept: "before the core swap"',
    )
    plan.add_argument(
        "--scheduled",
        action="store_true",
        help="a scheduler started this run, not a person. Recorded on the run; it "
        "does not change what the run does",
    )
    plan.add_argument(
        "--continue",
        dest="resume",
        nargs="?",
        const="",
        default=None,
        metavar="RUN",
        help=(
            "carry on from a stored run instead of starting over: every device it "
            "already read stays read and is not dialled again. No value means the "
            "latest run. Widen the scope at the same time to read what the old "
            "limits refused, e.g. --continue --depth 4 (decision 0043)"
        ),
    )
    _artifact_arguments(plan)
    plan.add_argument(
        "--with-routes",
        action="store_true",
        help="keep every VRF's prefixes in the snapshot - a much larger file (decision 0027)",
    )
    _scope_arguments(plan)
    plan.set_defaults(handler=_plan)

    find = commands.add_parser("find", help="which switch and port an end device is on")
    common(find)
    login(find)
    find.add_argument("reference", help="a MAC, an address, or a host name")
    find.add_argument("--run", default="latest", help="which stored run to read devices from")
    find.add_argument("--start", default="", metavar="DEVICE", help="ask this switch first")
    find.add_argument("--no-dns", action="store_true", help="do not resolve host names")
    find.set_defaults(handler=_find)

    drift = commands.add_parser("drift", help="what changed since the previous plan")
    common(drift)
    drift.add_argument("--run", default="latest", help="the newer run")
    drift.add_argument("--against", default="", help="the older run (default: the one before)")
    drift.set_defaults(handler=_drift)

    runs = commands.add_parser("runs", help="list the stored runs")
    common(runs)
    runs.set_defaults(handler=_runs)

    catalogue = commands.add_parser(
        "commands", help="print every command netmapper would send, as a commands.toml"
    )
    common(catalogue)
    catalogue.set_defaults(handler=_commands_view)

    anonymous = commands.add_parser(
        "anonymize", help="a pseudonymous copy of a stored run, safe to share"
    )
    common(anonymous)
    anonymous.add_argument("--run", default="latest", help="which stored run to copy")
    _artifact_arguments(anonymous)
    anonymous.set_defaults(handler=_anonymize)

    show = commands.add_parser("show", help="a stored run, or one device in it")
    common(show)
    show.add_argument("device", nargs="?", default="", help="name, address or id")
    show.add_argument("--run", default="latest", help="which stored run to read")
    show.set_defaults(handler=_show)

    return parser


__all__ = ["CliError", "layer_by_key", "main"]
