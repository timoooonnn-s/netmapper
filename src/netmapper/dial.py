"""Where sessions come from - which is not here (0020).

netmapper writes no runner of its own, not even a temporary one. That was
decided twice: 0017 extracted the session layer because four tools in this
estate had four copies of it, and 0020 put it inside fabric-weft as
`fabric_weft.session`, behind an optional extra, so the read-only guard every
one of those tools promises its users lives in exactly one place.

So this module is an import and a contract, and nothing else. It names what
netmapper needs from that layer, and when the layer is not installed it says so
in one sentence instead of raising `ModuleNotFoundError: netmiko` at somebody.

The contract is `collect.Dialler`:

    reachable(host) -> bool          one ICMP echo, to tell down from unreadable
    open(host, device_type="") -> Runner   a read-only session; Runner.run(command) -> str

`fabric_weft.session` is expected to offer a factory that takes a user name and
a password and returns something of that shape. Until it does, every path in
netmapper that needs a live device raises `SessionLayerMissing` - and everything
that does not (the model, the graph, grouping, the layers, all three renderers,
drift, and the whole of the test suite, which replays captures) works today.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .collect import Dialler

EXTRA = "fabric-weft[session]"
FACTORY_NAMES = ("dialler", "open_dialler", "Sessions")


class SessionLayerMissing(Exception):
    """The session layer is not installed, or does not offer what is needed."""


class _Factory(Protocol):
    def __call__(self, *, username: str, password: str, read_only: bool = True) -> Any: ...


def sessions(username: str, password: str, *, read_only: bool = True) -> Dialler:
    """A read-only dialler from `fabric_weft.session`.

    `read_only` is passed on and is never False from anywhere in netmapper: the
    guard is the session layer's job (0017) and this is the only place that could
    ask it for anything else.
    """
    try:
        import fabric_weft.session as layer  # noqa: PLC0415 - optional, by design
    except ImportError as exc:  # the extra is not installed
        raise SessionLayerMissing(
            f"netmapper needs the session layer from {EXTRA} to talk to a device "
            f"(decision 0020); it writes no SSH code of its own. "
            f"Install it with: pip install '{EXTRA}'"
        ) from exc

    factory = next(
        (getattr(layer, name) for name in FACTORY_NAMES if hasattr(layer, name)),
        None,
    )
    if factory is None:
        raise SessionLayerMissing(
            f"{EXTRA} is installed but offers none of {', '.join(FACTORY_NAMES)}. "
            f"netmapper needs a factory returning an object with "
            f"reachable(host) and open(host, device_type='')."
        )
    built: Any = factory(username=username, password=password, read_only=read_only)
    for required in ("reachable", "open"):
        if not callable(getattr(built, required, None)):
            raise SessionLayerMissing(
                f"{EXTRA} returned {type(built).__name__}, which has no {required}()."
            )
    # The Dialler protocol is structural, and the two checks above are the whole
    # of it. Anything else the layer offers is none of netmapper's business.
    dialler: Dialler = built
    return dialler
