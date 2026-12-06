# 0001 - Why the first implementation is being replaced

**2026-11-30**

## Context

The first implementation (commit `efeed74`) was written in one pass, parsers and
test fixtures together. Checked against the 19 real Fabric Engine captures in
fabric-weft:

- `show isis adjacencies`: **0 of 48** adjacencies parsed. The regex anchors the
  host name at end of line; real 9.4 output has `STATUS AREA AREA-NAME` after it.
  SPBM fabric links, the headline feature, never existed in practice.
- `show lldp neighbor`: right row count, wrong content. The remote interface
  became `"Extreme Networks 5520-24T-FabricEngine - 1000BaseTX Port 1/1"`,
  because `PortDescr` was preferred over `PortId: IfName 1/1`. That breaks link
  de-duplication, parallel-link separation and the oper-down rule.
- `show ip route`: on SPB routes the `NEXT` column holds a host name, not an
  address, so the next hop was dropped exactly where the fabric is.
- `show ip arp`: `LOCAL` rows and `ff:ff:ff:ff:ff:ff` became neighbour
  candidates, so a switch's own loopback turned into a node on its own map.
- netmiko 4.8 autodetect has no `extreme_vsp` entry. Without SNMP configured,
  every Fabric Engine switch ended as `ping_only`: **the flagship path did not
  work at all.** `engine.py`, `cli.py` and `config.py` had no test coverage, so
  72 green tests said nothing about it.

`show vlan mac-address-entry` and `show interfaces gigabitEthernet interface`
were correct (12/12 non-self, 522/522).

## Decision

Keep the architecture - read-only CLI, one JSON snapshot per run, confidence-
weighted edges, run diffing, terminal views, one self-contained HTML file.
Replace the foundation: parsing, transport, discovery strategy, fixtures and
repository layout. The user confirmed nothing external depends on the current
CLI or snapshot schema, so both may change.

## Consequences

`netmapper/plugins/extreme_voss.py`, `extreme_universal.py`, `fortigate.py`,
`checkpoint.py`, `generic.py` and the hand-written fixtures under
`tests/fixtures/` are deleted rather than fixed.
