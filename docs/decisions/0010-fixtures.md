# 0010 - Fixtures are real captures with golden JSON

**2026-11-30**

## Context

The first implementation's fixtures were written by hand alongside the parsers
that read them, so the tests were circular: 72 of them passed while the flagship
fabric path parsed nothing at all on real output (0001).

fabric-weft solved this already: captures carry their provenance, every fixture
is parsed in strict mode and compared to a committed `.json`, and
`pytest --update-golden` makes a parser change a reviewable diff. Its lab rat
seat refuses to write a parser for a command with no capture behind it.

The repository is public, so captures must be sanitised before they are
committed. The user agreed to provide sanitised output.

## Decision

netmapper's own fixtures are **stored runs**, not command output: a discovery
run against the GNS3 lab, committed with a golden snapshot, so the mapping from
fabric-weft records to devices, edges and findings is compared the same way.

Command output stays in fabric-weft, where it belongs (0004). netmapper's tests
reuse fabric-weft's captures through a fake SSH session that replays them, so a
discovery run can be tested end to end without a switch - which is what the
first implementation was missing.

No invented output. A mapping with no capture behind it is not written.

## Consequences

`engine.py` and the CLI get real coverage, which is where the only fatal bug
was.
