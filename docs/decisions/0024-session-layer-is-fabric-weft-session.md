# 0024 - The session layer is `fabric_weft.session` after all

**2026-12-07**

**Supersedes [0023](0023-session-layer-is-show-session.md). Reinstates the
address [0020](0020-session-layer-in-fabric-weft.md) named, for the reason 0020
did not have.**

## Context

0017 ruled that netmapper would not write a fourth copy of the session layer
this estate already has three of. Where that one copy lives has now moved
twice, and this record is the end of it.

0020 put it in fabric-weft as `fabric_weft.session`. 0023 moved it to
`show-session`, a repository of its own, on two arguments:

1. **The extraction already existed there.** It did, and I had just committed
   it and written its tests.
2. **fabric-weft was the wrong home anyway**, because its own decision 0002
   says the library never opens a connection and has no runtime dependencies.

Both arguments have since been answered, by work that landed in fabric-weft
rather than by anything here.

**The extraction exists in fabric-weft, from a better source.** `fabric_weft.session`
is extracted from `switch_migrator/connection.py` - 821 lines, the most complete
of the three copies, and the only one with the BOSS login ritual, the circuit
breaker and console-server support - together with its session dataclasses and
its contract tests. The read-only guard was rebuilt rather than copied, and now
separates what a caller may ask for (a read verb first, per platform) from the
closed set of literals the library sends to set a session up. That distinction
is what makes Junos safe, whose paging command begins with `set`.

**fabric-weft answered 0002 head-on rather than quietly.** Its
[0028](../../../fabric-engine-parser/docs/decisions/0028-session-layer.md)
amends 0002 point 1 and keeps point 2 exactly, on the reading that the promise
0002 makes is not "this repository contains no SSH code" but "installing
`fabric-weft` installs nothing but `fabric-weft`". netmiko and paramiko are its
`[session]` extra; the parsers import nothing from the subpackage, and a test
asserts it. That is a better answer than a second repository, which is what
0023 reached for because the amendment had not been written yet.

**And `show-session` is gone.** Its checkout was removed from this machine when
the extraction landed in fabric-weft. A plain reading of 0023 today would have
netmapper depend on something that does not exist.

## Decision

netmapper gets its sessions from **`fabric_weft.session`**, and depends on
**one** library rather than two.

`dial.py` does not change shape. It was written as an adapter against a name,
and the name is the only thing that moves: the API it uses - `Device`,
`Credentials`, `RunnerSettings`, `SshSettings`, `PROFILES`, `SshRunner`,
`AuthenticationFailed`, `ConnectionFailed` - is the same on both sides, because
both are the same extraction. The adapter still owns exactly three things, and
0023's description of them stands word for word:

1. **Which platform to open with** - VOSS unless told otherwise, because
   netmapper has not read `show sys-info` yet when it opens a session (0011).
2. **One ICMP echo**, which is how 0002 tells a device that is off from one
   that answered and refused us. A session layer rightly has no opinion about
   ICMP, so the `ping` subprocess stays here.
3. **Translating failures** - `AuthenticationFailed` to `DialFailed(refused=True)`,
   every other `ConnectionFailed` to `DialFailed(refused=False)` - so that
   "login refused" and "unreachable" stay different facts on the plan (0005).

## Consequences

- One dependency: `fabric-weft`, and `fabric-weft[session]` for a live run.
  netmapper already needed it for parsing (0004), so a jump host that can run
  the bundle needs nothing it did not already need.
- The bundle carries one library instead of two, and the session layer rides
  in with the parsers. `tools/make-bundle.py` has one entry in `LIBRARIES`.
- netmapper's test suite still runs with no SSH stack installed: the runner
  contract, the guard and both replay runners are standard library only, and
  `import fabric_weft` with nothing installed is pinned by fabric-weft's own
  suite.
- The read-only guarantee is still enforced twice over: netmapper only ever
  composes `show` commands, and every one is checked against the platform's
  read verbs inside `BaseRunner.run()` before it reaches a transport.
- **This decision rides on an open pull request.** `fabric_weft.session` is on
  fabric-weft's `session-layer` branch (PR #3), not on its `main`. Until that
  merges, a checkout of fabric-weft `main` has no session layer, and netmapper's
  live path with it fails the way an old fabric-weft does: one sentence naming
  the extra. Everything offline is unaffected.
- `show-session` is not resurrected. Rebuilding it would put the estate back to
  two copies of one layer, which is the thing 0017 exists to prevent.
