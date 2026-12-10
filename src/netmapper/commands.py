"""What netmapper sends to a device, and who gets to change it.

Every command this tool runs is a `(label, command)` pair. The **label** is the
contract: a platform module hands `output["lldp"]` to a particular parser, so a
label means one shape of output and cannot be invented from outside. The
**command** is just text, and text about somebody else's estate at that - which
release prints the table you want, which form of the command a 2016 ERS
tolerates, what the firewall team's box answers to. That is not knowledge this
repository can hold, and waiting for a release of netmapper to try a different
`show` is the wrong shape of problem.

So: the defaults live in the platform modules, next to the reasons each command
is run at all, and `commands.toml` overrides them per platform, per label and
per software release. Nothing else about a platform is configurable - a command
whose output nobody parses is a round trip for nothing, and a label netmapper
does not know is a typo, not a feature.

Two rules this module enforces, because the file is the one place a person can
type a command into netmapper:

*Read-only, still.* Every command, default or configured, must begin with a verb
on `VERBS`. netmapper has no code that could send a configuration command and
the session layer refuses one as well (0002); this is the third lock, on the one
door that was just opened. It is a guard against a slip, not against an operator
who means it - `show running-config` is read-only and prints SNMP communities in
the clear, and no parser here asks for it (`platforms.boss`).

*Nothing silent.* An unknown platform, an unknown label, a command that is not a
read or a release pattern that will not compile stops the run with the file and
the line named. A command somebody believes is in force and is not is worse than
no file at all.
"""

from __future__ import annotations

import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .names import Pattern, PatternError

DEFAULT_FILE = "commands.toml"
USER_FILE = Path.home() / ".config" / "netmapper" / DEFAULT_FILE

# A command has to start with one of these. `show` is every platform netmapper
# reads today; `display` is the same verb on Comware and VRP, and is here so
# that adding one of those is a parser and a file, not a change to this guard.
VERBS = frozenset({"show", "display"})

# Characters that have no business in a `show` command and every business in a
# command somebody is trying to smuggle past the verb check.
FORBIDDEN = ("\n", "\r", ";", "&", "`", "$(")

STEPS_KEY = "steps"
RELEASE_KEY = "release"
PROBE_KEY = "probe"
PLATFORM_KEYS = frozenset({STEPS_KEY, RELEASE_KEY, PROBE_KEY})


class CommandError(Exception):
    """A commands file that cannot be followed. Always says which file and why."""


def check(command: str, *, where: str = "") -> str:
    """One command, verified read-only, or `CommandError`.

    Called on the defaults too, in the tests: a guard that only ever sees
    configured input is a guard nobody has checked against the real thing.
    """
    text = command.strip()
    prefix = f"{where}: " if where else ""
    if not text:
        raise CommandError(f"{prefix}an empty command is not a command")
    for character in FORBIDDEN:
        if character in text:
            raise CommandError(f"{prefix}{text!r} contains {character!r}")
    verb = text.split()[0].lower()
    if verb not in VERBS:
        raise CommandError(
            f"{prefix}{text!r} does not start with {' or '.join(sorted(VERBS))}. "
            f"netmapper only ever reads (decision 0002)."
        )
    return text


@dataclass(frozen=True)
class Defaults:
    """One platform's commands as this repository ships them.

    `groups` are the names a platform module asks for - "identity", "ports",
    "fabric_wide" - and exist so that a platform can run some of its commands
    before it knows what release it is talking to, and the rest afterwards.
    """

    probe: str
    groups: Mapping[str, tuple[tuple[str, str], ...]]

    @property
    def labels(self) -> tuple[str, ...]:
        return tuple(label for steps in self.groups.values() for label, _ in steps)

    def command(self, label: str) -> str:
        for steps in self.groups.values():
            for known, command in steps:
                if known == label:
                    return command
        return ""


@dataclass(frozen=True)
class ReleaseOverride:
    """Commands that apply only to the software releases a pattern matches."""

    pattern: Pattern
    steps: Mapping[str, str]


@dataclass(frozen=True)
class Overrides:
    """What the file says about one platform. Every field is optional."""

    probe: str = ""
    steps: Mapping[str, str] = field(default_factory=dict)
    releases: tuple[ReleaseOverride, ...] = ()

    def for_release(self, release: str) -> Mapping[str, str]:
        """The overrides in force for a device running `release`.

        The first matching release block wins, so a specific pattern written
        above a broad one does what it looks like it does. Its commands sit on
        top of the platform-wide ones.
        """
        merged = dict(self.steps)
        for override in self.releases:
            if release and override.pattern.matches(release):
                merged.update(override.steps)
                break
        return merged


@dataclass(frozen=True)
class Catalogue:
    """Every platform's commands: the defaults, with a file folded in.

    One of these is built per run and handed to the platform instances, so what
    a run sends is decided once, up front, and is printable (`netmapper
    commands`) rather than scattered across three modules and a config file.
    """

    overrides: Mapping[str, Overrides] = field(default_factory=dict)
    source: Path | None = None

    def of(self, platform: str) -> Overrides:
        return self.overrides.get(platform, Overrides())

    def probe(self, platform: str, defaults: Defaults) -> str:
        return self.of(platform).probe or defaults.probe

    def steps(
        self,
        platform: str,
        defaults: Defaults,
        *groups: str,
        release: str = "",
    ) -> tuple[tuple[str, str], ...]:
        """`(label, command)` for the named groups, overrides applied.

        Order is the default order, always: a file says what to send, never in
        what sequence, because the sequence is the platform module's business
        (identity first, the fabric-wide tables last).
        """
        configured = self.of(platform).for_release(release)
        wanted = groups or tuple(defaults.groups)
        return tuple(
            (label, configured.get(label, command))
            for group in wanted
            for label, command in defaults.groups.get(group, ())
        )

    def command(self, platform: str, defaults: Defaults, label: str, *, release: str = "") -> str:
        """One labelled command, overrides applied.

        For a step a platform runs on its own rather than in a group - the
        per-VRF route table, which is one command per routing instance the
        device turned out to have.
        """
        return self.of(platform).for_release(release).get(label) or defaults.command(label)

    def configured(self, platform: str, label: str) -> bool:
        """Did the file change this one? For `netmapper commands` to mark it."""
        return label in self.of(platform).steps or any(
            label in override.steps for override in self.of(platform).releases
        )


def find_file(given: str | Path | None = None) -> Path | None:
    """The commands file to read: the one named, else `./commands.toml`, else the
    one under `~/.config`, else none at all.
    """
    if given:
        path = Path(given)
        if not path.is_file():
            raise CommandError(f"no commands file at {path}")
        return path
    for candidate in (Path(DEFAULT_FILE), USER_FILE):
        if candidate.is_file():
            return candidate
    return None


def load(given: str | Path | None = None, *, known: Mapping[str, Defaults]) -> Catalogue:
    """Read the commands file, or return the defaults when there is none.

    `known` is the platforms that exist and the labels each one parses - passed
    in rather than imported, because this module must not know what a platform
    is, and because it is what makes a typo an error instead of a line nobody
    reads.
    """
    path = find_file(given)
    if path is None:
        return Catalogue()
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CommandError(f"cannot read {path}: {exc}") from exc

    unknown = sorted(set(raw) - set(known))
    if unknown:
        raise CommandError(
            f"{path} has {', '.join(unknown)}, which is not a platform netmapper reads. "
            f"Known: {', '.join(sorted(known))}."
        )
    return Catalogue(
        overrides={
            platform: _platform(raw[platform], known[platform], f"{path}: [{platform}]")
            for platform in raw
        },
        source=path,
    )


def _platform(raw: Any, defaults: Defaults, where: str) -> Overrides:
    if not isinstance(raw, dict):
        raise CommandError(f"{where} must be a table")
    unknown = sorted(set(raw) - PLATFORM_KEYS)
    if unknown:
        raise CommandError(
            f"{where} has {', '.join(unknown)}. Known: {', '.join(sorted(PLATFORM_KEYS))}."
        )
    probe = raw.get(PROBE_KEY, "")
    if not isinstance(probe, str):
        raise CommandError(f"{where} probe must be a string")
    return Overrides(
        probe=check(probe, where=f"{where} probe") if probe.strip() else "",
        steps=_steps(raw.get(STEPS_KEY, {}), defaults, f"{where}.{STEPS_KEY}"),
        releases=_releases(raw.get(RELEASE_KEY, {}), defaults, f"{where}.{RELEASE_KEY}"),
    )


def _steps(raw: Any, defaults: Defaults, where: str) -> Mapping[str, str]:
    """`label = "show something"`, for labels this platform actually parses."""
    if not isinstance(raw, dict):
        raise CommandError(f"{where} must be a table of label = command")
    unknown = sorted(set(raw) - set(defaults.labels))
    if unknown:
        raise CommandError(
            f"{where} has {', '.join(unknown)}, which netmapper does not read on this "
            f"platform. A command nobody parses is a round trip for nothing. "
            f"Known: {', '.join(defaults.labels)}."
        )
    steps = {}
    for label, command in raw.items():
        if not isinstance(command, str):
            raise CommandError(f"{where} {label} must be a string")
        steps[label] = check(command, where=f"{where} {label}")
    return steps


def _releases(raw: Any, defaults: Defaults, where: str) -> tuple[ReleaseOverride, ...]:
    """`[platform.release."8.*"]`, in the order the file writes them."""
    if not isinstance(raw, dict):
        raise CommandError(
            f'{where} must be tables keyed by a release pattern, e.g. [... .release."8.*"]'
        )
    overrides = []
    for pattern, steps in raw.items():
        try:
            compiled = Pattern.parse(pattern)
        except PatternError as exc:
            raise CommandError(f"{where} {pattern!r}: {exc}") from exc
        overrides.append(
            ReleaseOverride(
                pattern=compiled,
                steps=_steps(steps, defaults, f'{where}."{pattern}"'),
            )
        )
    return tuple(overrides)


def as_toml(known: Mapping[str, Defaults], catalogue: Catalogue) -> str:
    """The effective catalogue as a `commands.toml` somebody can edit.

    Printed by `netmapper commands`. It is valid TOML on purpose: the quickest
    way to own one command is to dump this, delete every line but that one, and
    keep the file. Keeping the whole dump works too and means exactly what it
    says - that every command in it is now yours and a later version of
    netmapper will not change them.
    """
    lines = [
        "# netmapper commands - what this run would send, and where each came from.",
        "# Edit, keep the lines you want to own, delete the rest: anything absent",
        "# falls back to the version that ships with netmapper.",
    ]
    if catalogue.source:
        lines.append(f"# Read from {catalogue.source}")
    for platform, defaults in known.items():
        overrides = catalogue.of(platform)
        lines += ["", f"[{platform}]"]
        lines.append(_line(PROBE_KEY, catalogue.probe(platform, defaults), bool(overrides.probe)))
        lines += ["", f"[{platform}.{STEPS_KEY}]"]
        for group, steps in defaults.groups.items():
            lines.append(f"# {group}")
            for label, command in steps:
                lines.append(
                    _line(
                        label,
                        overrides.steps.get(label, command),
                        label in overrides.steps,
                    )
                )
        for override in overrides.releases:
            lines += ["", f'[{platform}.{RELEASE_KEY}."{override.pattern.text}"]']
            lines += [_line(label, command, True) for label, command in override.steps.items()]
    return "\n".join(lines) + "\n"


def _line(key: str, command: str, configured: bool) -> str:
    return f'{key} = "{command}"' + ("  # from your file" if configured else "")


def defaults_of(platforms: Iterable[Any]) -> dict[str, Defaults]:
    """`{key: Defaults}` for the platforms given, in their own order.

    `Any` because a platform is a Protocol in `platforms.base` and importing it
    here would be a cycle. Every platform carries `key` and `defaults`.
    """
    return {platform.key: platform.defaults for platform in platforms}


def every_default(known: Mapping[str, Defaults]) -> list[tuple[str, str]]:
    """Every command this repository ships, named, for the test that checks that
    all of them pass the same read-only guard the configured ones do.
    """
    every: list[tuple[str, str]] = []
    for platform, defaults in known.items():
        every.append((f"{platform} probe", defaults.probe))
        for group, steps in defaults.groups.items():
            every += [(f"{platform} {group} {label}", command) for label, command in steps]
    return every


__all__ = [
    "VERBS",
    "Catalogue",
    "CommandError",
    "Defaults",
    "Overrides",
    "ReleaseOverride",
    "as_toml",
    "check",
    "defaults_of",
    "every_default",
    "find_file",
    "load",
]
