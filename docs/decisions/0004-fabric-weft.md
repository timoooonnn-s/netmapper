# 0004 - All Fabric Engine parsing comes from fabric-weft

**2026-11-30**

## Context

fabric-weft already parses every command netmapper needs and about thirty more,
with typed frozen dataclasses, strict mode, per-line skip reporting, and golden
JSON compared against real captures. switch-migrator and migration-check both
vendor it. The first netmapper implementation hand-rolled its own regexes for
six of those commands and got two of them wrong (0001).

## Decision

netmapper contains no Fabric Engine parsing of its own. It calls fabric-weft and
maps its records onto the topology model. A command netmapper needs that
fabric-weft cannot parse yet is a change to fabric-weft, not a local regex.

## Consequences

A release that changes an output format is fixed once, in one place, for three
tools. netmapper's own tests cover the mapping from fabric-weft records to
devices and edges, not the text parsing.

netmapper is pinned to a `fabric-weft` version and the bundle carries it, so a
jump host never has a netmapper and a fabric-weft that disagree.
