"""What a run needs that is not on the network: a seed, a scope, site names and
credentials.

Two rules shape this module.

*The password is never on disk.* It comes from the environment or from a prompt,
and a config file that contains one is rejected rather than quietly honoured -
because netmapper runs as a person, every time, and there is no unattended run
to need a stored secret (0021).

*A config file is optional.* Everything here has a default that works, so
netmapper runs with nothing but a seed and a prompt. The file exists to name
sites - so a plan is headed "Frankfurt DC1" instead of `gx-11` - and to set the
pace, and it is `netmapper.toml` in the working directory unless told otherwise.

Nothing else is configurable from a file. Scope is a flag on the command, not a
setting, because the scope of a run is a property of that run (0012).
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
from .site import SitePattern, SiteRules

DEFAULT_FILE = "netmapper.toml"
USER_FILE = Path.home() / ".config" / "netmapper" / DEFAULT_FILE

USER_ENV = "NETMAPPER_USER"
# The variable name, not a secret.
PASSWORD_ENV = "NETMAPPER_PASSWORD"

# Keys a file may set. Anything else is a typo, and a typo in a config file that
# is silently ignored is a setting somebody thinks is in force.
FILE_KEYS = frozenset(
    {"seed", "plans", "workers", "pace", "max_sessions", "expand_hops", "oui_file", "site"}
)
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
    expand_hops: int = 2
    oui_file: str | None = None
    sites: SiteRules = field(default_factory=SiteRules)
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
    ) -> Options:
        """The discovery options for one run: the file's settings plus its scope."""
        return Options(
            workers=max(1, self.workers),
            pace=max(0.0, self.pace),
            max_sessions=max(1, self.max_sessions),
            expand_hops=max(0, self.expand_hops if expand_hops is None else expand_hops),
            fabric_engine_only=fabric_engine_only,
            expand=expand,
            oui_file=self.oui_file,
            keep_routes=keep_routes,
            max_hops=max_hops,
            areas=tuple(areas),
            sites=tuple(only_sites),
            site_rules=self.sites,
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
        expand_hops=_whole(raw, "expand_hops", path, 2),
        oui_file=_text(raw, "oui_file", path) or None,
        sites=_sites(raw.get("site", []), path),
        source=path,
    )


def _sites(raw: Any, path: Path) -> SiteRules:
    """`[[site]] name = "Frankfurt DC1", patterns = ["gx-11-*"]`.

    Patterns are matched against the short host name, lower-cased, in the order
    they are written - so a specific pattern can precede a broad one.
    """
    if not isinstance(raw, list):
        raise ConfigError(f"{path}: [[site]] must be a list of tables")
    patterns: list[SitePattern] = []
    for entry in raw:
        if not isinstance(entry, dict) or not str(entry.get("name", "")).strip():
            raise ConfigError(f"{path}: every [[site]] needs a name")
        globs = entry.get("patterns", [])
        if not isinstance(globs, list) or not all(isinstance(glob, str) for glob in globs):
            raise ConfigError(f"{path}: site {entry['name']}: patterns must be a list of strings")
        patterns.append(
            SitePattern(
                name=str(entry["name"]).strip(),
                patterns=tuple(glob.strip().lower() for glob in globs if glob.strip()),
            )
        )
    return SiteRules(patterns=tuple(patterns))


def _text(raw: dict[str, Any], key: str, path: Path) -> str:
    value = raw.get(key, "")
    if not isinstance(value, str):
        raise ConfigError(f"{path}: {key} must be a string")
    return value.strip()


def _whole(raw: dict[str, Any], key: str, path: Path, default: int) -> int:
    value = raw.get(key, default)
    if not isinstance(value, int) or isinstance(value, bool) or value < 1:
        raise ConfigError(f"{path}: {key} must be a whole number of at least 1")
    return value


def _number(raw: dict[str, Any], key: str, path: Path, default: float) -> float:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int | float) or value < 0:
        raise ConfigError(f"{path}: {key} must be a number of at least 0")
    return float(value)
