# 0013 - The plan is the product

**2026-12-06.** Reframes 0001 section "what it is for". Does not supersede a
record; 0007 (infrastructure only) is confirmed by it.

## Context

The first framing was incident triage: a terminal view of a part of the network
while something is broken. That framing was weak and should have been challenged
sooner. During an incident the engineer has netcheat and a shell, and can type
`show isis adjacencies` in ten seconds - a tool competing with that has to be
much faster than the person to earn the login.

The user pivoted: use it to create network plans. Asked what a plan is for, the
answer was precise - "it's about seeing how NETWORK devices are connected", and
"network plans for us are mostly used for network devices, rather no actual end
devices".

## Decision

The product is the plan: a current, correct picture of how the network devices
are connected, generated from the live network.

Troubleshooting is not dropped, it is demoted to two views over the same model:

- **drift** - what changed since the previous plan;
- **find** - which switch and port an end device is on (0008).

Those two are what make the tool worth running between audits. A plan that is
only generated before an audit is stale documentation with extra steps.

## Consequences

Completeness and honest labelling matter more than they did. A plan with silent
gaps is worse than no plan, because people trust it: every gap is marked on the
picture, and 0005's evidence nodes carry their reason.

The terminal stops being the main way to look at topology. It keeps `find`,
`drift` and the run summary.
