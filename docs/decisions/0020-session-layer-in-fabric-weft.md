# 0020 - The session layer goes into fabric-weft

**Superseded by [0023](0023-session-layer-is-show-session.md), whose own
successor [0024](0024-session-layer-is-fabric-weft-session.md) arrives back at
the address this one named.**

**2026-12-06.** Supersedes 0017 (the session layer becomes a shared library).

## Context

0017 called for a new library beside fabric-weft. The user redirected it into
fabric-weft itself: "take the connection part into the fabric-weft project. Or
somewhere else, open for that decision."

One repo fewer, one bundle fewer, and one place for "talking to an Extreme
device" is the right instinct. It collides with something recorded though:
fabric-weft's decision 0002 is zero runtime dependencies, standard library only.
A session layer needs netmiko and paramiko. A hard dependency would force them
onto every consumer of the parser - including migration-check, which imports
fabric-weft for parsing and keeps netmiko as an optional `[capture]` extra, and
TRuffle, which is standard-library-only by design and would never take it.

fabric-weft already carries the pattern that resolves this: the `[capture]`
extra, described in its own pyproject as "only for `tools/capture.py`, never
imported by the library".

## Decision

The layer lives in fabric-weft as a subpackage, `fabric_weft.session`, behind a
new optional extra. `import fabric_weft` and every parser keep working with
nothing installed; `import fabric_weft.session` without the extra fails with a
message naming the extra, not an ImportError on netmiko. Nothing in the parsers
imports the session layer.

`paramiko` is pinned below 4.x there, for the reason switch-migrator pins it:
4.x dropped the ssh-dss host keys old ERS/BOSS gear still needs.

netmapper depends on `fabric-weft[session]` and writes no session code of its
own, not even temporarily.

## Consequences

fabric-weft's zero-dependency guarantee survives for the users who rely on it,
and the read-only guard that every tool in the estate promises its users now
lives in exactly one place.

The running extraction was briefed for a new repo and has been redirected.
