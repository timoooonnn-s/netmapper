"""The adapter onto the session layer (0024).

There is no switch here and no SSH stack needed: what is worth testing is the
three things the adapter actually owns - which platform a session opens as,
what one ICMP echo means, and whether a failure comes back as "refused" or as
"unreachable", which is the difference between two very different lines on a
plan (0005).

The session layer itself is tested in fabric-weft, where it lives. A fake
stands in for it here, shaped exactly like the part of `fabric_weft.session`
this module touches, so these tests say what netmapper asks for rather than
what netmiko does.
"""

from __future__ import annotations

import builtins
import subprocess
from dataclasses import dataclass
from typing import Any

import pytest

from netmapper import dial
from netmapper.collect import DialFailed
from netmapper.dial import SessionLayerMissing, Sessions, sessions

# ------------------------------------------------------- a stand-in for the layer


class ConnectionFailed(Exception):
    pass


class AuthenticationFailed(ConnectionFailed):
    pass


@dataclass(frozen=True)
class Profile:
    platform: Any
    netmiko_device_type: str


class FakePlatform(str):
    @property
    def value(self) -> str:
        return str(self)


VOSS = FakePlatform("voss")
ERS = FakePlatform("ers")


@dataclass
class FakeRunner:
    name: str
    closed: bool = False

    def run(self, command: str) -> str:
        return f"{self.name}: {command}"

    def close(self) -> None:
        self.closed = True


@dataclass
class FakeLayer:
    """What `fabric_weft.session` looks like from inside `dial`, nothing more."""

    fail: Exception | None = None
    opened: list[dict[str, Any]] = None  # type: ignore[assignment]

    ConnectionFailed = ConnectionFailed
    AuthenticationFailed = AuthenticationFailed
    PROFILES = {  # noqa: RUF012 - mirrors the real mapping's shape
        VOSS: Profile(platform=VOSS, netmiko_device_type="extreme_vsp"),
        ERS: Profile(platform=ERS, netmiko_device_type="extreme_ers"),
    }

    def __post_init__(self) -> None:
        self.opened = []

    # the dataclasses the adapter fills in
    def Device(self, **kwargs: Any) -> dict[str, Any]:
        return kwargs

    def Credentials(self, **kwargs: Any) -> dict[str, Any]:
        return kwargs

    def SshSettings(self, **kwargs: Any) -> dict[str, Any]:
        return kwargs

    def RunnerSettings(self, **kwargs: Any) -> dict[str, Any]:
        return kwargs

    def SshRunner(
        self, device: dict[str, Any], creds: dict[str, Any], settings: dict[str, Any]
    ) -> FakeRunner:
        self.opened.append({"device": device, "creds": creds, "settings": settings})
        if self.fail is not None:
            raise self.fail
        return FakeRunner(name=device["name"])


@pytest.fixture
def layer() -> FakeLayer:
    return FakeLayer()


def dialler(layer: FakeLayer, **kwargs: Any) -> Sessions:
    return Sessions(username="reader", password="s3cret", layer=layer, **kwargs)


# ------------------------------------------------------------------ the session


def test_a_session_opens_as_voss_when_nobody_has_said_otherwise(layer: FakeLayer) -> None:
    """netmapper has not read `show sys-info` yet when it opens a session."""
    runner = dialler(layer).open("10.0.0.1")
    assert runner.name == "10.0.0.1"
    assert layer.opened[0]["device"]["platform"] == VOSS


def test_a_platform_may_be_named_either_way(layer: FakeLayer) -> None:
    """An inventory says `ers`; a netmiko driver says `extreme_ers`. Both work."""
    dialler(layer).open("10.0.0.1", device_type="ers")
    dialler(layer).open("10.0.0.2", device_type="extreme_ers")
    assert [call["device"]["platform"] for call in layer.opened] == [ERS, ERS]


def test_a_platform_the_layer_does_not_know_says_what_it_does(layer: FakeLayer) -> None:
    with pytest.raises(SessionLayerMissing) as raised:
        dialler(layer).open("10.0.0.1", device_type="fortigate")
    assert "ers" in str(raised.value)


def test_the_credential_goes_to_the_layer_and_not_into_a_repr(layer: FakeLayer) -> None:
    """0021: one person's password, held for one run, printed nowhere."""
    live = dialler(layer)
    live.open("10.0.0.1")
    assert layer.opened[0]["creds"] == {"username": "reader", "password": "s3cret"}
    assert "s3cret" not in repr(live)


# ---------------------------------------------------------------- the two no's


def test_a_refused_login_is_refused_and_not_unreachable(layer: FakeLayer) -> None:
    """A box that rejected us is a different fact from a box that is off (0005)."""
    layer.fail = AuthenticationFailed("sw-1: authentication failed")
    with pytest.raises(DialFailed) as raised:
        dialler(layer).open("10.0.0.1")
    assert raised.value.refused
    assert "authentication failed" in str(raised.value)


def test_any_other_connect_failure_is_not_refused(layer: FakeLayer) -> None:
    layer.fail = ConnectionFailed("sw-1: TCP connection to device failed")
    with pytest.raises(DialFailed) as raised:
        dialler(layer).open("10.0.0.1")
    assert not raised.value.refused


def test_the_host_is_named_once(layer: FakeLayer) -> None:
    """Both sides put the device in front of the message; the reader wants one."""
    layer.fail = ConnectionFailed("10.0.0.1: TCP connection to device failed")
    with pytest.raises(DialFailed) as raised:
        dialler(layer).open("10.0.0.1")
    assert str(raised.value) == "10.0.0.1: TCP connection to device failed"


def test_a_failure_is_one_line(layer: FakeLayer) -> None:
    """netmiko's timeout is a multi-paragraph essay; a plan has one line for it."""
    layer.fail = ConnectionFailed("sw-1: ReadTimeout\n\nThings you might try:\n- ...")
    with pytest.raises(DialFailed) as raised:
        dialler(layer).open("10.0.0.1")
    assert "Things you might try" not in str(raised.value)


# ------------------------------------------------------------------------ ICMP


def test_a_host_that_answers_is_reachable(layer: FakeLayer) -> None:
    assert dialler(layer).reachable("127.0.0.1")


def test_a_host_that_does_not_answer_within_the_deadline_is_not(
    layer: FakeLayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ping that never comes back is the answer, not an error to shrug at."""

    def timeout(*args: Any, **kwargs: Any) -> Any:
        raise subprocess.TimeoutExpired(cmd="ping", timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout)
    assert not dialler(layer).reachable("192.0.2.7")


def test_with_no_ping_to_run_the_login_decides(
    layer: FakeLayer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Drawing a device as unreachable because the jump host has no ping is worse
    than letting the login say what really happened."""
    monkeypatch.setattr("netmapper.dial.shutil.which", lambda _name: None)
    assert dialler(layer).reachable("192.0.2.7")


# ------------------------------------------------------------- without a layer


def test_a_missing_layer_says_what_to_install(monkeypatch: pytest.MonkeyPatch) -> None:
    """0024: one sentence naming the extra, not `ModuleNotFoundError: netmiko`.

    The subpackage is the thing that can be absent: an old fabric-weft parses
    perfectly well and has no `session` in it, so the import that fails is
    `from fabric_weft import session` and not `import fabric_weft`.
    """
    real_import = builtins.__import__

    def refuse(name: str, *args: Any, **kwargs: Any) -> Any:
        fromlist = args[2] if len(args) > 2 else kwargs.get("fromlist") or ()
        if name == "fabric_weft" and "session" in fromlist:
            raise ImportError("this fabric-weft has no session layer")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", refuse)
    with pytest.raises(SessionLayerMissing) as raised:
        sessions("reader", "s3cret")
    assert "fabric-weft[session]" in str(raised.value)


def test_there_is_no_writing_session_to_ask_for() -> None:
    """The guard is the layer's and cannot be widened from here (0017)."""
    with pytest.raises(SessionLayerMissing):
        sessions("reader", "s3cret", read_only=False)


def test_an_old_ers_negotiation_failure_names_the_library_not_the_switch() -> None:
    """Old ERS/BOSS only speaks SHA-1 key exchange, and paramiko 4 dropped it.

    The session layer still appends those algorithms to paramiko's preference
    lists - that is switch-migrator's trick, extracted with the rest of it -
    but there is nothing left to append on a modern install, so the failure
    comes back as an unreadable negotiation error. This turns it into the one
    sentence that fixes it (0030).
    """
    failure = Exception("10.0.0.9: Incompatible ssh peer (no acceptable kex algorithm)")
    hint = dial._legacy_hint(failure)
    if dial._paramiko_lost_legacy():
        assert "paramiko>=3.4,<4" in hint
    else:
        assert hint == ""


def test_an_ordinary_login_failure_gets_no_such_hint() -> None:
    """A wrong password is not an algorithm problem, and must not read like one."""
    assert dial._legacy_hint(Exception("10.0.0.9: authentication failed")) == ""
