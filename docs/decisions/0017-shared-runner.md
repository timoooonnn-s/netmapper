# 0017 - The session layer becomes a shared library

**Superseded by [0020](0020-session-layer-in-fabric-weft.md).**

**2026-12-06.** Supersedes 0003's dependency list; see 0018 for the rest of it.

## Context

0004 moved parsing to fabric-weft on the grounds that netmapper would otherwise
be a third copy. Reading switch-migrator properly showed the larger duplication
is not parsing at all: it is the session layer.

`switch_migrator/connection.py` is 821 lines - a runner interface, live, offline
and dry-run runners, legacy-algorithm enablement for old ERS SSH, the BOSS login
ritual, error detection, retry and a circuit breaker. migration-check has its
own. TRuffle has its own. netmapper's first implementation had a 281-line toy
next to it.

Offered the three ways out, the user chose to extract it.

## Decision

The runner is extracted into a library beside fabric-weft: one `run(command) ->
str` contract, a live SSH runner, an offline runner that replays captures, the
read-only guard, platform dispatch and the BOSS login ritual. netmapper is its
first consumer; switch-migrator and migration-check migrate onto it afterwards.

netmapper writes no runner of its own, not even a temporary one. Until the
library exists, netmapper is built and tested against the offline runner
contract, which its tests need regardless (0010).

## Consequences

The read-only guard lives in one place for every tool that touches a device,
which is where a guarantee of that kind belongs.

netmapper's real SSH path is blocked on the extraction. Everything else - model,
graph, grouping, layers, both renderers, drift, find - is not, because all of it
is tested through replayed captures.
