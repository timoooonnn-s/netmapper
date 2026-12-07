# 0023 - The session layer is `show-session`, not `fabric_weft.session`

**Superseded by [0024](0024-session-layer-is-fabric-weft-session.md):** the
layer landed in fabric-weft, which amended its own 0002 to take it, and this
repository no longer exists.

**2026-12-06**

**Supersedes [0020](0020-session-layer-in-fabric-weft.md).**

## Context

0017 ruled that netmapper would not write a fourth copy of the session layer
this estate already has three of. 0020 then placed that layer inside fabric-weft
as `fabric_weft.session`, behind an optional extra, and `dial.py` was written as
an import and a contract against that name.

Two things make that the wrong address.

**The extraction already exists.** `show-session` (`/Users/admin/dev/work/show-session`)
is that layer, written out of switch-migrator's `connection.py`: the runner
contract with the read-only guard as a template method, the live `SshRunner`
with its five phases, `OfflineRunner` and `DryRunRunner`, the BOSS Ctrl-Y login
ritual, legacy algorithm enablement, the console-server route, the circuit
breaker, and per-platform profiles for VOSS, ERS and Junos. Its own decision
0001 names netmapper as a consumer and rejects "vendoring into netmapper" as
"the fourth copy with extra steps". Writing `fabric_weft.session` now would be
the fifth.

**fabric-weft is the wrong home anyway.** Its decision 0002 is explicit: the
library takes the text of a command and returns records, it never opens a
connection, and it has no runtime dependencies. A session layer inside it
contradicts its first rule about itself, extra or no extra.

## Decision

netmapper gets its sessions from **`show-session`**. `dial.py` stays what it
was - the one place that binds netmapper to a session layer - and becomes a thin
adapter: it builds a `show_session.SshRunner` per device and presents the
`Dialler` contract `collect.py` expects.

The adapter owns three small things, and nothing else:

1. **Which platform to open with.** netmapper does not know what a device is
   until it has read `show sys-info` from it, so a session is opened as VOSS
   unless the caller says otherwise. Fabric Engine is the flagship (0011) and
   the netmiko driver for a box that turns out to be something else is a
   question for the platform that claims it.
2. **ICMP.** 0002 wants one echo to tell a device that is off from one that
   answered and refused us. That is netmapper's own policy, not a session
   concern, and show-session rightly has no opinion about it - so a `ping`
   subprocess lives here. Where there is no `ping` to run, a host counts as
   reachable and the login decides: a wrong "unreachable" is worse than a
   login error that says what really happened.
3. **Translating failures.** show-session's `AuthenticationFailed` becomes
   netmapper's `DialFailed(refused=True)`, every other `ConnectionFailed`
   becomes `DialFailed(refused=False)`. That difference is what puts "login
   refused" rather than "unreachable" on the plan (0005).

Everything else - the transport, the privilege step, paging, retries, the
circuit breaker, and above all the read-only guard - stays on the other side of
that import. netmapper still writes no session code of its own, which was the
point of 0017 and is unchanged.

## Consequences

- netmapper depends on `show-session`, and on `show-session[ssh]` for a live
  run. The core of show-session is standard library only, so netmapper's test
  suite still runs with no SSH stack installed.
- The read-only guarantee is now enforced twice over: netmapper only ever
  composes `show` commands, and every one of them is checked against the
  platform's read verbs before it reaches a transport. A command netmapper got
  wrong is refused before there is a socket.
- `fabric_weft.session` is not written, and fabric-weft keeps its own 0002.
- show-session gained `AuthenticationFailed` as a subclass of
  `ConnectionFailed`, so this adapter does not have to read an error message to
  tell a refused login from a dead box.
- show-session's `OfflineRunner` replays `<root>/<device>/<command slug>.txt`,
  which is the layout netmapper's own test fake already uses. Those two can be
  folded together later; they are left apart for now because the fake also
  records what was asked, which is what the read-only tests assert on.
