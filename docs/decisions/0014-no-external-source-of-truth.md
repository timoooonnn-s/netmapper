# 0014 - The network is the only input

**2026-12-06**

## Context

switch-migrator reads AixBOMS, the company's DCIM: cabling, patch panels, and a
patch cable number per link (`switch_migrator/aixboms.py`, 847 lines). The
obvious idea was to compare the generated plan against it and report where live
reality and the documented record disagree.

Put to the user, this was rejected: "I'd want it to work fully in the network
too, with no aixboms outputs."

That is the right call, and the reason is stronger than the idea it rejects. A
plan that needs an export from another system is a plan you cannot produce on
the day you need one. The export is someone else's job, it is stale by an
unknown amount, and its absence would block the tool completely.

## Decision

netmapper takes nothing but credentials and a seed. No DCIM, no IPAM, no
inventory file, no spreadsheet. Everything on the plan comes from a device that
was asked, or is marked as inferred from what a device said about something else
(0005).

Drift is therefore against **netmapper's own previous run**, not against an
external record.

## Consequences

The tool works in a lab, at a new site, during an outage, and in a company that
has no DCIM at all.

Comparing the plan against AixBOMS stays possible later as a separate reader
over netmapper's snapshot format, by whoever wants it. It is not part of the
tool and nothing in the tool depends on it.
