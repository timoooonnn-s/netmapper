"""What a run needs that is not on the network: a seed, a scope, site names and
credentials.

Two rules shape this module.

*The password is never on disk.* It comes from the environment or from a prompt,
and a config file that contains one is rejected rather than quietly honoured -
because netmapper runs as a person, every time, and there is no unattended run
to need a stored secret (0021).

*A config file is optional.* Everything here has a default that works, so
netmapper runs with nothing but a seed and a prompt. The file exists for the
things that are true of an estate rather than of one run: what the sites are
called, what the host names mean, and which names this tool may log in to. It
is `netmapper.toml` in the working directory unless told otherwise.

The scope of one run stays on the command line (0012), and every scope key in
the file is a default for the flag of the same name - `--depth` beats `depth`,
and the flag is still how you narrow one run without editing anything. What the
file is for is the limit you want to hold whoever runs it and whatever they
type: `[dial] never` is not a default, it is a line nothing on the command line
can widen (0034).
"""

from __future__ import annotations

import getpass
import os
import tomllib
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

from .collect import Options
from .names import (
    ROLE_WORDS,
    DialRules,
    Pattern,
    PatternError,
    RoleClass,
    RoleRules,
    parse_patterns,
)
from .site import SitePattern, SiteRules

DEFAULT_FILE = "netmapper.toml"
USER_FILE = Path.home() / ".config" / "netmapper" / DEFAULT_FILE

USER_ENV = "NETMAPPER_USER"
# The variable name, not a secret.
PASSWORD_ENV = "NETMAPPER_PASSWORD"

# Keys a file may set. Anything else is a typo, and a typo in a config file that
# is silently ignored is a setting somebody thinks is in force.
FILE_KEYS = frozenset(
    {
        "seed",
        "plans",
        "commands",
        "workers",
        "pace",
        "max_sessions",
        "depth",
        "expand_hops",
        "confirm",
        "max_time",
        "with_endpoints",
        "scope",
        "oui_file",
        "site",
        "roles",
        "dial",
    }
)
DIAL_KEYS = frozenset({"only", "never"})
FORBIDDEN_KEYS = frozenset({"password", "pass", "secret", "credentials"})


class ConfigError(Exception):
    """A config file that cannot be followed. Always says which file and why."""


@dataclass(frozen=True)
class Credentials:
    """One person's login, held in memory for the length of one run (0021)."""

    username: str
    password: str = field(repr=False)  # never printed, never logged, never stored

    def __str__(self) -> str:
        return f"{self.username} (password not shown)"


def credentials(username: str = "", *, ask: bool = True) -> Credentials:
    """The login to use: the environment first, then the person at the keyboard.

    `NETMAPPER_PASSWORD` is for a run somebody is driving from a shell they
    already own - not for a scheduled job, which 0021 rules out entirely.
    """
    user = username or os.environ.get(USER_ENV) or getpass.getuser()
    password = os.environ.get(PASSWORD_ENV, "")
    if not password:
        if not ask:
            raise ConfigError(f"no password: set {PASSWORD_ENV} or run this interactively")
        password = getpass.getpass(f"password for {user}: ")
    if not password:
        raise ConfigError("no password given")
    return Credentials(username=user, password=password)


@dataclass
class Config:
    """Everything a run was told, from the file and the command line together."""

    seed: str = ""
    plans: Path = Path("plans")
    workers: int = 4
    pace: float = 0.0
    max_sessions: int = 200
    depth: int | None = None
    # Ask before each wave of logins. In the file as well as on the command
    # line, because somebody who wants to be asked wants to be asked every time,
    # not whenever they remember the flag (0036).
    confirm: bool = False
    # Seconds a run may spend opening sessions; 0 is no limit.
    max_time: float = 0.0
    with_endpoints: bool = False
    scope: str = ""  # hops from the seed; None is no limit of its own
    expand_hops: int = 2
    oui_file: str | None = None
    commands: str | None = None  # a commands.toml, if it is not beside this file
    sites: SiteRules = field(default_factory=SiteRules)
    roles: RoleRules = field(default_factory=RoleRules)  # what host names mean (0034)
    dial: DialRules = field(default_factory=DialRules)  # which names may be dialled
    source: Path | None = None  # which file this came from, for `netmapper runs`

    def options(
        self,
        *,
        expand: bool = True,
        max_hops: int | None = None,
        areas: Sequence[str] = (),
        only_sites: Sequence[str] = (),
        keep_routes: bool = False,
        expand_hops: int | None = None,
        fabric_engine_only: bool = False,
        dial_only: Sequence[str] = (),
        never_dial: Sequence[str] = (),
        through: Sequence[str] = (),
    ) -> Options:
        """The discovery options for one run: the file's settings plus its scope.

        A flag that was not given is `None` and leaves the file's value alone.
        The two name lists are the exception and add up: a `--never-dial` on the
        command line is one more name nobody logs in to, never one fewer (0034).
        """
        return Options(
            workers=max(1, self.workers),
            pace=max(0.0, self.pace),
            max_sessions=max(1, self.max_sessions),
            expand_hops=max(0, self.expand_hops if expand_hops is None else expand_hops),
            fabric_engine_only=fabric_engine_only,
            expand=expand,
            oui_file=self.oui_file,
            keep_routes=keep_routes,
            max_hops=self.depth if max_hops is None else max_hops,
            dial_rules=_with_flags(self.dial, only=dial_only, never=never_dial, through=through),
            areas=tuple(areas),
            sites=tuple(only_sites),
            site_rules=self.sites,
            role_rules=self.roles,
            with_endpoints=self.with_endpoints,
            budget_seconds=self.max_time,
        )

    def with_overrides(self, **overrides: object) -> Config:
        """A copy with the command line's values on top. Empty values do nothing."""
        given = {key: value for key, value in overrides.items() if value not in (None, "", 0)}
        return replace(self, **given)  # type: ignore[arg-type]


def find_file(given: str | Path | None = None) -> Path | None:
    """The config file to read: the one named, else `./netmapper.toml`, else the
    one under `~/.config`, else none at all.
    """
    if given:
        path = Path(given)
        if not path.is_file():
            raise ConfigError(f"no config file at {path}")
        return path
    for candidate in (Path(DEFAULT_FILE), USER_FILE):
        if candidate.is_file():
            return candidate
    return None


def load(given: str | Path | None = None) -> Config:
    """Read the config file, or return the defaults when there is none."""
    path = find_file(given)
    if path is None:
        return Config()
    try:
        raw = tomllib.loads(path.read_text())
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}") from exc
    return _from_raw(raw, path)


def _from_raw(raw: dict[str, Any], path: Path) -> Config:
    forbidden = sorted(FORBIDDEN_KEYS & set(raw))
    if forbidden:
        raise ConfigError(
            f"{path} sets {', '.join(forbidden)}. A password is never read from a file - "
            f"use {PASSWORD_ENV} or the prompt (decision 0021)."
        )
    unknown = sorted(set(raw) - FILE_KEYS)
    if unknown:
        raise ConfigError(
            f"{path} sets {', '.join(unknown)}, which netmapper does not use. "
            f"Known keys: {', '.join(sorted(FILE_KEYS))}."
        )
    return Config(
        seed=_text(raw, "seed", path),
        plans=Path(_text(raw, "plans", path) or "plans"),
        workers=_whole(raw, "workers", path, 4),
        pace=_number(raw, "pace", path, 0.0),
        max_sessions=_whole(raw, "max_sessions", path, 200),
        depth=_hops(raw, "depth", path),
        expand_hops=_whole(raw, "expand_hops", path, 2, least=0),
        oui_file=_text(raw, "oui_file", path) or None,
        commands=_text(raw, "commands", path) or None,
        confirm=_flag(raw, "confirm", path),
        max_time=_number(raw, "max_time", path, 0.0),
        with_endpoints=_flag(raw, "with_endpoints", path),
        scope=_text(raw, "scope", path),
        sites=_sites(raw.get("site", []), path),
        roles=_roles(raw.get("roles", {}), path),
        dial=_dial(raw.get("dial", {}), path),
        source=path,
    )


def _flag(raw: dict[str, Any], key: str, path: Path) -> bool:
    value = raw.get(key, False)
    if not isinstance(value, bool):
        raise ConfigError(f"{path}: {key} must be true or false, not {value!r}")
    return value


def _sites(raw: Any, path: Path) -> SiteRules:
    """`[[site]] name = "Frankfurt DC1", patterns = ["gx-11-*"]`.

    Patterns are matched against the host name in the order they are written -
    so a specific pattern can precede a broad one - in the same dialect as
    `[roles]` and `[dial]` (see `names`).
    """
    if not isinstance(raw, list):
        raise ConfigError(f"{path}: [[site]] must be a list of tables")
    patterns: list[SitePattern] = []
    for entry in raw:
        if not isinstance(entry, dict) or not str(entry.get("name", "")).strip():
            raise ConfigError(f"{path}: every [[site]] needs a name")
        name = str(entry["name"]).strip()
        patterns.append(
            SitePattern(
                name=name,
                patterns=_patterns(entry.get("patterns", []), path, f"site {name}: patterns"),
            )
        )
    return SiteRules(patterns=tuple(patterns))


def _roles(raw: Any, path: Path) -> RoleRules:
    """`[roles] firewall = ["fw-???-???*"]`, in the order the file writes them.

    The keys are the four things a name can say a box is, and a key netmapper
    does not know is an error rather than a line somebody believes is in force.
    """
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: [roles] must be a table of word = [patterns]")
    unknown = sorted(set(raw) - set(ROLE_WORDS))
    if unknown:
        raise ConfigError(
            f"{path}: [roles] has {', '.join(unknown)}, which is not a device class. "
            f"Known: {', '.join(sorted(ROLE_WORDS))}."
        )
    classes = []
    for word, patterns in raw.items():
        classes.append(
            RoleClass(
                word=word,
                role=ROLE_WORDS[word],
                patterns=_patterns(patterns, path, f"[roles] {word}"),
            )
        )
    return RoleRules(classes=tuple(classes))


def _dial(raw: Any, path: Path) -> DialRules:
    """`[dial] only = [...]`, `never = [...]`: which names may be logged in to."""
    if not isinstance(raw, dict):
        raise ConfigError(f"{path}: [dial] must be a table with only and/or never")
    unknown = sorted(set(raw) - DIAL_KEYS)
    if unknown:
        raise ConfigError(
            f"{path}: [dial] has {', '.join(unknown)}. Known: {', '.join(sorted(DIAL_KEYS))}."
        )
    return DialRules(
        only=_patterns(raw.get("only", []), path, "[dial] only"),
        never=_patterns(raw.get("never", []), path, "[dial] never"),
    )


def _patterns(raw: Any, path: Path, where: str) -> tuple[Pattern, ...]:
    """A list of host name patterns, in the dialect `names` documents."""
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise ConfigError(f"{path}: {where} must be a list of strings")
    try:
        return parse_patterns(raw)
    except PatternError as exc:
        raise ConfigError(f"{path}: {where}: {exc}") from exc


def _with_flags(
    rules: DialRules, *, only: Sequence[str], never: Sequence[str], through: Sequence[str]
) -> DialRules:
    """The file's dial rules plus what this command added. Patterns, not strings,
    so a bad one from the command line fails the same way a bad one in the file
    does.
    """
    if not (only or never or through):
        return rules
    try:
        return DialRules(
            only=rules.only + parse_patterns(only),
            never=rules.never + parse_patterns(never),
            through=rules.through + parse_patterns(through),
        )
    except PatternError as exc:
        raise ConfigError(str(exc)) from exc


def _text(raw: dict[str, Any], key: str, path: Path) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        raise ConfigError(f"{path}: {key} must be a string")
    return value.strip()


def _whole(raw: dict[str, Any], key: str, path: Path, default: int, *, least: int = 1) -> int:
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < least:
        raise ConfigError(f"{path}: {key} must be a whole number of at least {least}")
    return value


def _hops(raw: dict[str, Any], key: str, path: Path) -> int | None:
    """A hop limit, or `None` when the file sets none. 0 is a limit, not "unset":
    `depth = 0` is "read the seed and nothing else", which is a thing to ask for.
    """
    if key not in raw:
        return None
    return _whole(raw, key, path, 0, least=0)


def _number(raw: dict[str, Any], key: str, path: Path, default: float) -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        raise ConfigError(f"{path}: {key} must be a number of at least 0")
    return float(value)
