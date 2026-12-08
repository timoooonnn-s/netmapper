"""A fake SSH session that replays fabric-weft's captures (decision 0010).

netmapper owns no command output. fabric-weft already holds real captures, one
folder per device, one file per command, named after the command - so a
discovery run can be tested end to end against real switch output by replaying
those folders. That is the test the first implementation did not have: 72 green
tests while the flagship path parsed nothing on real output (0001).

The captures live in the fabric-weft checkout rather than in the installed
package, so a netmapper installed from the bundle has no fixtures and these
tests skip. That is deliberate: it is a development dependency, not a runtime
one.
"""

from __future__ import annotations

import importlib.util
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from netmapper.collect import DialFailed


def _captures() -> Path | None:
    """fabric-weft's `tests/fixtures`, when we are running against a checkout."""
    spec = importlib.util.find_spec("fabric_weft")
    if spec is None or not spec.origin:
        return None
    checkout = Path(spec.origin).resolve().parents[2]  # src/fabric_weft/__init__.py
    fixtures = checkout / "tests" / "fixtures"
    return fixtures if fixtures.is_dir() else None


CAPTURES = _captures()


class Refused(Exception):
    """What a switch does with a command it does not have. Never fatal (0005)."""


@dataclass
class Replay:
    """A `Runner` that answers from a capture folder and records what was asked.

    Two things it is for beyond replaying: `commands` is what the read-only test
    asserts against, and a command with no capture behind it raises `Refused`,
    which is the only honest answer - inventing output would make the fixture
    lie (0010).
    """

    directory: Path
    name: str = "replay"
    # The netmiko profile this session was opened with. Recorded rather than
    # ignored because which profile a box is dialled with is a decision of its
    # own now (0032), and the only way to see a decision is to watch it.
    device_type: str = ""
    commands: list[str] = field(default_factory=list)
    closed: bool = False

    def run(self, command: str) -> str:
        self.commands.append(command)
        path = self.directory / f"{command.strip().lower().replace(' ', '_')}.txt"
        if not path.is_file():
            raise Refused(f"{self.name}: no capture for {command!r} in {self.directory.name}")
        return path.read_text()

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def replay() -> Callable[[str], Replay]:
    """`replay("fe-9.4-gns3-lab6-fe-01")` -> a `Replay` over that capture folder."""

    def open_capture(folder: str) -> Replay:
        if CAPTURES is None:
            pytest.skip("fabric-weft captures are only present in a checkout")
        directory = CAPTURES / folder
        if not directory.is_dir():
            pytest.skip(f"fabric-weft has no capture folder {folder}")
        return Replay(directory=directory, name=folder)

    return open_capture


@dataclass
class Estate:
    """A fake estate for a whole run: which host answers, and with what.

    `dialled` is what the discovery tests assert against - decision 0007 is only
    kept if netmapper never tries to log in to a phone, and the only way to see
    that is to watch who it called.
    """

    folders: dict[str, str]  # host -> capture folder
    refuses: set[str] = field(default_factory=set)  # answers ICMP, rejects the login
    mute: set[str] = field(default_factory=set)  # answers ICMP, never gives a prompt
    down: set[str] = field(default_factory=set)  # answers nothing
    sessions: list[Replay] = field(default_factory=list)

    def reachable(self, host: str) -> bool:
        if host in self.down:
            return False
        return host in self.folders or host in self.refuses or host in self.mute

    def open(self, host: str, *, device_type: str = "") -> Replay:
        if host in self.refuses:
            raise DialFailed(host, "authentication failed", refused=True)
        if host in self.mute:
            raise DialFailed(host, "no CLI prompt within the timeout")
        if host not in self.folders:
            raise DialFailed(host, "no route to host")
        session = Replay(
            directory=_fixtures() / self.folders[host], name=host, device_type=device_type
        )
        self.sessions.append(session)
        return session

    @property
    def dialled(self) -> list[str]:
        return [session.name for session in self.sessions]

    @property
    def profiles(self) -> list[tuple[str, str]]:
        """`(host, netmiko profile)` per session opened, in order (0032)."""
        return [(session.name, session.device_type) for session in self.sessions]

    def commands_to(self, host: str) -> list[str]:
        return [
            command
            for session in self.sessions
            if session.name == host
            for command in session.commands
        ]


def _fixtures() -> Path:
    if CAPTURES is None:  # pragma: no cover - the estate fixture skips first
        raise RuntimeError("no fabric-weft captures")
    return CAPTURES


@pytest.fixture
def estate() -> Callable[..., Estate]:
    """`estate({"10.0.0.1": "fe-9.4-gns3-lab6-fe-01"})` -> a `Dialler`."""

    def build(folders: dict[str, str], **kwargs: object) -> Estate:
        if CAPTURES is None:
            pytest.skip("fabric-weft captures are only present in a checkout")
        missing = [name for name in folders.values() if not (CAPTURES / name).is_dir()]
        if missing:
            pytest.skip(f"fabric-weft has no capture folder {', '.join(missing)}")
        return Estate(folders=folders, **kwargs)  # type: ignore[arg-type]

    return build
