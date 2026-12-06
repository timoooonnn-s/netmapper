# 0012 - Built for 150+ nodes

**2026-11-30**

## Context

The user put the network at over 150 nodes. The first implementation assumed 10
to 300 and showed it: a pure-Python O(n^2) force layout run for 250 iterations,
a flat node list with no grouping, and a device cap of 200 that silently stopped
expanding mid-run.

At 150+ nodes a flat force-directed blob is not a quick overview of anything.

## Decision

- **Grouping is the layout.** Nodes are grouped by SPB area and by site, taken
  from the IS-IS area and the host naming convention, and each group is laid out
  on its own and then placed. A group can be collapsed to one box in both the
  terminal tree and the HTML map.
- **Scope is a flag, not a cap.** `--depth`, `--area` and `--site` limit what is
  read. Hitting a limit is reported as a finding, never a silent stop.
- **Concurrency is bounded and reported.** A worker pool with a default well
  under the number of devices, so a discovery run does not open 150 sessions
  against one TACACS server.

## Consequences

The first useful screen is a dozen group boxes, not 150 circles, and the detail
is one keystroke away.
