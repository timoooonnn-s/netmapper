# 0003 - Standard library, netmiko, fabric-weft

**Superseded by [0018](0018-dependencies.md).**

**2026-11-30**

## Context

The tool runs on the work server and is delivered as a one-file bundle, the way
TRuffle, switch-migrator and migration-check are. The user said `networkx`
"sounds fine but can't guarantee". Anything that must come from the internal
mirror is a thing that can block a deployment during an incident.

`networkx` was used for five things: connected components, articulation points,
bridges, a GraphML writer, and a graph object the layout did not use.

## Decision

Dependencies: the standard library, `netmiko` (SSH), and `fabric-weft` (parsing,
itself standard library only).

`networkx` is removed. Connected components, articulation points and bridges are
about 60 lines of iterative depth-first search; written out, they are also
easier to keep deterministic than a library whose traversal order may change.
GraphML and DOT export are dropped with it (see 0009).

## Consequences

The bundle carries netmapper and a vendored `fabric-weft`, same shape as
migration-check's bundle. On the target only netmiko and paramiko come from pip.

The graph algorithms must be tested on their own, with fixed node orders, since
there is no longer a reference implementation to compare against.
