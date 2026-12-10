"""What a platform has to produce, and the contract it reads a device through.

A platform does one job: given an open session to one device, fill in a `Device`
and list what that device claims is attached to it. It resolves nothing - it has
no idea whether the neighbour it just read about is a device netmapper knows.
Turning claims into links is `collect`'s job, once every device has been read.

The session itself comes from `fabric-weft[session]` (decision 0020); netmapper
declares only the shape it needs, below.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, TypeVar, runtime_checkable

import fabric_weft as weft

from ..commands import Defaults
from ..model import Device, Source


@runtime_checkable
class Runner(Protocol):
    """The session contract, as `switch-migrator`'s `BaseRunner` defines it.

    netmapper implements none of this. The live runner, the replaying runner and
    the read-only guard all live in the shared library; the tests use a
    replaying fake. Keeping the surface this small is what makes that true.
    """

    name: str

    def run(self, command: str) -> str: ...
    def close(self) -> None: ...


@dataclass
class Claim:
    """One device's assertion that something sits on one of its ports.

    Carries whatever identified the far end - a system id, a host name, an
    address, a MAC - because which of those is available depends entirely on the
    source, and `collect` resolves against all of them.
    """

    source: Source
    local_port: str = ""
    remote_system_id: str = ""
    remote_name: str = ""
    remote_address: str = ""
    remote_mac: str = ""
    remote_port: str = ""
    remote_description: str = ""
    # What the far end says it is - LLDP's `Br / Rt`. Not stored on the plan:
    # `collect` reads it to decide whether a session is worth attempting at all,
    # so a printer that speaks LLDP is never dialled (0006 stage 2).
    remote_capabilities: str = ""
    vrf: str = ""  # for a next-hop claim: which routing instance it was in
    tags: tuple[str, ...] = ()
    adjacency_state: str = ""
    bundle_id: int | None = None
    speed_mbps: int | None = None

    def identifies_anything(self) -> bool:
        return bool(
            self.remote_system_id or self.remote_name or self.remote_address or self.remote_mac
        )


@dataclass(frozen=True)
class FabricMember:
    """A node the fabric's own database knows about.

    This is the whole point of decision 0006: read from one switch, and every
    member of the SPB fabric is named before anything is crawled.
    """

    system_id: str
    host_name: str = ""
    nickname: str = ""
    area: str = ""


@dataclass
class Collected:
    """Everything one session produced."""

    device: Device
    claims: list[Claim] = field(default_factory=list)
    fabric_members: list[FabricMember] = field(default_factory=list)


class Platform(Protocol):
    """A platform netmapper can read."""

    key: str
    netmiko_device_type: str
    # The one command that makes this family introduce itself. `collect` runs it
    # to find out what it has dialled, so it must be cheap, read-only, and
    # answerable before anything is known about the box (0032). An instance
    # attribute, not a constant: `commands.toml` may correct it (0035).
    probe: str
    # Every command this platform knows how to send, as the code ships them,
    # labelled. The labels are the contract - each feeds one parser - and the
    # text is what a file may override (0035).
    defaults: Defaults

    def identifies(self, banner: str) -> bool:
        """True when this platform recognises itself in a probe's reply.

        Any platform is offered any probe's output, not only its own: an ERS
        introduces itself in `show sys-info` just as a VOSS box does.
        """
        ...

    def collect(
        self, runner: Runner, device: Device, *, deep: bool, keep_routes: bool = False
    ) -> Collected:
        """Read one device. `deep` asks for the fabric-wide tables as well.

        `keep_routes` asks for every prefix to be kept rather than summarised
        (0027). It changes what is stored, never what is run: the commands and
        the time they take are the same.

        Must not raise for a command the device refused: a platform records the
        problem on the device and carries on, because a plan with one missing
        table beats no plan (and every gap is drawn, decision 0013).
        """
        ...


def collect_steps(
    runner: Runner,
    device: Device,
    steps: Sequence[tuple[str, str]],
) -> dict[str, str]:
    """Run `(label, command)` pairs, keeping the text of each that worked.

    One refused or broken command never stops the rest - it lands in
    `device.problems`, which the plan shows on that device rather than hiding.
    """
    output: dict[str, str] = {}
    for label, command in steps:
        try:
            output[label] = runner.run(command)
        except Exception as exc:
            device.problems.append(f"{command}: {exc}")
    return output


RecordT = TypeVar("RecordT")
Parse = Callable[..., "weft.ParseResult[RecordT]"]


def records(
    device: Device, output: dict[str, str], label: str, parse: Parse[RecordT]
) -> tuple[RecordT, ...]:
    """Parse one step's output, noting on the device anything unreadable in it."""
    text = output.get(label)
    if text is None:  # the command itself failed; collect_steps already said so
        return ()
    result = parse(text)
    note_skipped(device, result)
    return result.records


def note_skipped(device: Device, result: weft.ParseResult[Any]) -> None:
    """Record lines the parser could not read - but not an empty table.

    fabric-weft reports a missing table as a skipped line with no text. On a
    switch with no MLT and no vIST that is the honest answer, not a problem, and
    a plan full of "no MLT table" is a plan nobody reads (0005 cuts the other
    way here: a gap is drawn, an absence is not a gap).
    """
    for skipped in result.skipped:
        if skipped.line.strip():
            device.problems.append(f"{result.command}: {skipped.reason}: {skipped.line.strip()}")


def uptime_word(uptime: Any) -> str:
    """A timedelta from a switch; the short word the inventory layer prints."""
    seconds = int(getattr(uptime, "total_seconds", lambda: 0)())
    if seconds <= 0:
        return ""
    days, rest = divmod(seconds, 86400)
    hours, minutes = divmod(rest // 60, 60)
    return f"{days}d {hours:02d}h{minutes:02d}" if days else f"{hours:02d}h{minutes:02d}"
