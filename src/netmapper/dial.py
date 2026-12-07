"""Where sessions come from - which is not here (0017, 0024).

netmapper writes no runner of its own. Four tools in this estate had four copies
of the session layer; `fabric_weft.session` is the one copy they are being
folded into, and it owns everything between "we have a host and a credential"
and "we have the text of a `show` command": the transport, the privilege step,
verified paging-off, retries, the circuit breaker, the BOSS login ritual - and
the read-only guard that is the whole promise.

So this module is an adapter and nothing else. It turns a user name and a
password into the `Dialler` that `collect` asks for, and it owns exactly three
things that are netmapper's and not a session layer's:

* **which platform to open with**, because netmapper does not know what a box is
  until it has read `show sys-info` from it;
* **one ICMP echo**, which is how 0002 tells a device that is off from one that
  answered and refused us;
* **translating a failure** into `DialFailed`, so that "login refused" and
  "unreachable" stay different facts on the plan (0005).

Everything that does not need a device - the model, the graph, grouping, the
layers, all four renderers, drift, and the whole test suite, which replays
captures - works with no SSH stack installed at all, because the session
layer's core is standard library only and `SshRunner` is behind fabric-weft's
`[session]` extra.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .collect import DialFailed, Dialler
from .platforms.base import Runner

if TYPE_CHECKING:  # pragma: no cover - typing only
    pass

EXTRA = "fabric-weft[session]"
DEFAULT_PLATFORM = "voss"

PING_SECONDS = 3.0
"""How long one echo gets. Short on purpose: it is asked once per device, and a
device that needs longer than this to answer a ping is a finding of its own."""


class SessionLayerMissing(Exception):
    """The session layer is not installed, or not the shape netmapper needs."""


def _layer() -> Any:
    """`fabric_weft.session`, or one sentence saying what to install."""
    try:
        from fabric_weft import session  # noqa: PLC0415 - optional at import time, by design
    except ImportError as exc:
        raise SessionLayerMissing(
            f"netmapper needs the session layer to talk to a device (decision 0024); "
            f"it writes no SSH code of its own. Install it with: pip install '{EXTRA}'"
        ) from exc
    return session


def _ssh_runner(layer: Any) -> Any:
    """`fabric_weft.session.SshRunner`, which is the half that needs netmiko.

    The session layer imports netmiko inside the connect itself, so an installed
    core with no SSH stack fails at the first dial as a `ConnectionFailed` whose
    message names the extra - which `open` turns into a `DialFailed` like any
    other. This branch is for a layer that cannot produce the class at all.
    """
    try:
        return layer.SshRunner
    except (AttributeError, ImportError) as exc:
        raise SessionLayerMissing(
            f"the session layer offers no SshRunner: {exc}. Install it with: pip install '{EXTRA}'"
        ) from exc


@dataclass
class Sessions:
    """A read-only dialler over `fabric_weft.session`.

    One of these per run, shared by every worker; one `SshRunner` per device per
    thread, which is what the session layer says is safe.
    """

    username: str
    password: str = field(repr=False)
    platform: str = DEFAULT_PLATFORM
    read_timeout: int = 60
    layer: Any = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.layer is None:
            self.layer = _layer()

    # -- ICMP ---------------------------------------------------------------

    def reachable(self, host: str) -> bool:
        """One echo. False only when the host is demonstrably not answering.

        Where there is no `ping` to run - a locked-down jump host, a container -
        this says yes and lets the login decide. A device wrongly drawn as
        unreachable is a worse answer than a login error that says what actually
        happened (0005).
        """
        ping = shutil.which("ping")
        if ping is None:
            return True
        count = "-n" if sys.platform.startswith("win") else "-c"
        try:
            done = subprocess.run(  # our own argument list, no shell
                [ping, count, "1", host],
                capture_output=True,
                timeout=PING_SECONDS,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return False  # no echo inside the deadline is the answer, not an error
        except OSError:
            return True  # cannot tell; let the login answer it
        return done.returncode == 0

    # -- the session --------------------------------------------------------

    def open(self, host: str, *, device_type: str = "") -> Runner:
        """A live read-only session, or `DialFailed` saying which kind of no.

        `device_type` names the platform to open as - `voss`, `ers`, `junos`, or
        a netmiko driver name for the same. Empty means VOSS: netmapper has not
        read `show sys-info` yet when it opens a session, and Fabric Engine is
        what it is for (0011).
        """
        layer = self.layer
        platform = self._platform(device_type)
        device = layer.Device(name=host, host=host, platform=platform)
        credentials = layer.Credentials(username=self.username, password=self.password)
        settings = layer.RunnerSettings(ssh=layer.SshSettings(read_timeout=self.read_timeout))
        try:
            runner: Runner = _ssh_runner(layer)(device, credentials, settings)
        except layer.AuthenticationFailed as exc:
            raise DialFailed(host, _reason(exc, host), refused=True) from exc
        except layer.ConnectionFailed as exc:
            raise DialFailed(host, _reason(exc, host) + _legacy_hint(exc)) from exc
        return runner

    def _platform(self, device_type: str) -> Any:
        """A platform name, a netmiko driver name, or nothing, to a `Platform`."""
        layer = self.layer
        wanted = (device_type or self.platform).strip().lower()
        for candidate in layer.PROFILES.values():
            if wanted in (str(candidate.platform.value), candidate.netmiko_device_type):
                return candidate.platform
        raise SessionLayerMissing(
            f"no session profile for {device_type!r}; the session layer knows "
            f"{', '.join(sorted(p.value for p in layer.PROFILES))}"
        )


# What an SSH negotiation failure looks like when the far end is old gear. The
# session layer already appends the SHA-1 kex, the CBC ciphers and the ssh-rsa
# host keys old ERS/BOSS needs to paramiko's preference lists - but paramiko
# itself removed most of them in 4.0, so on a modern install there is nothing
# to fall back to and the failure is a negotiation error nobody can read (0030).
_NEGOTIATION = (
    "no matching key exchange",
    "no matching host key",
    "no matching cipher",
    "incompatible ssh peer",
    "incompatible version",
)


def _legacy_hint(exc: Exception) -> str:
    """One clause added to a negotiation failure, naming the actual cause.

    Only when the installed paramiko has lost the algorithms, so a host that
    could in principle negotiate is never blamed on the library.
    """
    text = str(exc).lower()
    if not any(word in text for word in _NEGOTIATION):
        return ""
    if not _paramiko_lost_legacy():
        return ""
    return (
        " - this looks like gear that only speaks SHA-1 key exchange, and the "
        "installed paramiko no longer implements it: a host that must reach old "
        "ERS/BOSS needs 'paramiko>=3.4,<4'"
    )


def _paramiko_lost_legacy() -> bool:
    """Has this paramiko dropped what old gear needs? Measured, not assumed."""
    try:
        from paramiko.transport import Transport  # noqa: PLC0415 - optional, like the layer
    except ImportError:
        return False
    # These two tables are what paramiko's own legacy helpers read as well.
    known = {**Transport._kex_info, **Transport._key_info}
    return "diffie-hellman-group14-sha1" not in known or "ssh-rsa" not in known


def _reason(exc: Exception, host: str = "") -> str:
    """The first line of a failure, with the host said once.

    The session layer names the device at the front of its message, and `DialFailed`
    puts the host in front of whatever it is given, so without this the line
    reads `10.0.0.1: 10.0.0.1: ...`.
    """
    text = str(exc).strip()
    line = text.splitlines()[0] if text else exc.__class__.__name__
    prefix = f"{host}: "
    while host and line.startswith(prefix):
        line = line[len(prefix) :]
    return line


def sessions(username: str, password: str, *, read_only: bool = True) -> Dialler:
    """The dialler for one run.

    `read_only` exists to be impossible to turn off from here: the guard is the
    session layer's and applies to every command it is ever given (0017), so
    there is nothing for this flag to switch. It is refused rather than ignored,
    because a caller that passes False believes something that is not true.
    """
    if not read_only:
        raise SessionLayerMissing(
            "netmapper has no writing session to offer: every command goes through "
            "the session layer's read-only guard, and nothing here can widen it."
        )
    dialler: Dialler = Sessions(username=username, password=password)
    return dialler
