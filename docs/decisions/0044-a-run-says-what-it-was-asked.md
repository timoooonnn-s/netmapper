# 0044 - A run says what it was asked, and drift will not compare two questions

**2026-12-14**

## Context

netmapper is to start running on a schedule, while people keep making runs of
their own by hand. Both land in one run store, and until now the code could not
tell them apart.

`RunInfo` recorded the seed, whether the run stopped early, and what it carried
on from. It did not record the **limits the run was given**, although `plan`
prints all of them before it opens a session (0036). And `store.previous_to`
was literally "the run immediately before this one": no check of either.

Two failures follow. Neither raises anything; both produce a large, plausible
drift report, which is why they would have gone unnoticed.

**A run that did not finish becomes the baseline.** Its plan is marked
incomplete and says so, but a diff against it reports every device it never
reached as having vanished - and then as having come back the next night.

**A run that asked a different question becomes the baseline.** This is the
likelier one. A nightly sweep at 03:00, a `--scope seed` look at one switch at
14:00 to answer a ticket, and the next sweep compares itself against the look:
~190 devices and every link with them reported gone, then back again the night
after.

`RunInfo.complete` already existed. Nothing consulted it.

## Decision

**A run records the limits it ran with.** `model.Bounds`, derived from
`scope.Options` and from nothing else, stored on every run by `Discovery` when
it finishes. Deriving it at the end rather than the start is deliberate: by
then `--scope site` has resolved to the site the seed turned out to be at, so
what is written down is what the run actually did.

**A run records who started it and what it is called.** `trigger` is `manual`
or `scheduled`; `--scheduled` sets it and changes nothing else. `label` is a
name a person gave the run - `--label "before the core swap"` - so a run can be
found, and so retention can be told to keep it.

**`previous_to` is gone, replaced by `baseline_for`.** It returns the newest
earlier run that is both complete and comparable, together with **every run it
passed over and why**. Keeping the old function alongside the new one was
rejected: the naive choice is the trap this record is about, and leaving it in
the module invites the next caller to reach for it.

**Comparable means the same seed and the same coverage.** A plan is a walk out
from one switch (0043), so two walks from different seeds cover different
estates. `Bounds.coverage` is the subset of the limits that decides *which
devices can appear on a plan*: the hop limits, the session cap, the area and
site filters, the dial patterns, whether the fabric is read, whether endpoints
are drawn, whether routes are kept. Workers, pace and the time budget are
deliberately excluded - they change how long a run takes, not what it may
reach, and a budget that was spent stopped the run, which `complete` catches.

It is compared as one key rather than field by field, so that a limit added to
`Bounds` and forgotten in `coverage` cannot silently widen what drift will
compare.

**What was skipped is reported, always.** `Drift` carries the list and
`drift_report` prints it, including when nothing was skipped. A baseline chosen
silently is a baseline nobody can check.

**`--against` still compares anything.** Somebody who types a run id has said
which two plans they mean. That is also how an incomplete or
differently-scoped run is deliberately compared after all.

## Consequences

`netmapper runs` now prints the trigger, the label and an incomplete marker
beside each run, because the information is otherwise recorded and invisible.

Snapshot schema 5. A run written under 4 loads unchanged and gets default
bounds and `trigger = "manual"`, which is what it was.

`baseline_for` may read more than one snapshot to find a usable one, so there
is `load_info`, which parses a run's own record without rebuilding a megabyte
of devices. In the ordinary case - the previous run is comparable - it reads
one.

Drift can now say "there are nine runs and none of them asked your question",
which is a different problem from "there is only one run" and has a different
fix. Both messages name what to do next.

This is the first of the changes that unattended runs need
(docs/PLAN-inventory-and-scheduling.md, phase 1). It is a correctness fix
rather than a feature: the two failures above are reachable today, by hand.
