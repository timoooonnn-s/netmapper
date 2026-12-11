# 0043 - Carrying on from where it stopped

`netmapper plan --continue` takes a stored run as its starting state. Every
device that was read stays read and is never dialled again; the waves pick up
from the ones that were only ever seen.

## Why

The run that prompted this read 400+ devices. Watching it, stopping it to look
at the plan, and then wanting the rest is the normal way to work with
something that takes that long - and until now the only way to get the rest
was to start over and pay for every session again.

There is a second use that turned out to matter as much: **widening**.
`--continue --depth 4` on a run that finished at 2 reads exactly what the old
limit refused. The out-of-scope findings (0012) already say what was left out;
this is how you go and get it.

## What makes it possible

Nothing extra is stored. The two things discovery needs that are not in a
snapshot both come back out of one:

**The fabric roster.** A member is a device with an SPB system id that IS-IS
put on the plan, and the nickname is the tell: it exists only in the link
state database. Taken from the plan, not from a fresh login - which is what
lets a resume open no session at all when there is nothing left to read.

**Hop counts.** These are deliberately *not* in the snapshot. A hop count is a
fact about one run's walk, not about the network, and a number on disk that
nobody can check goes stale silently. The links are in the snapshot and the
distance follows from them: breadth-first from the seed.

That gives the same answer a fresh run computes. `_place` writes down the
first reporter's distance plus one, and waves are breadth-first, so the first
device to name something is always the nearest one that could - which is what
a breadth-first search finds. A device no link reaches keeps no distance,
which is the honest answer and the one `_unplaced_gate` is written for (0037).

## What it costs, and what is said about it

The stored plan is a snapshot of a moment. Continuing an hour later is the
point. Continuing next week merges last week's readings with today's into one
plan that claims to be one sweep of an estate, and nothing in the output would
otherwise say which half is which.

So a continued run older than six hours puts a `carried-over` warning on the
plan naming how many devices came from when, and every continued run records
`continued_from`. 0005 says a reading carries where it came from; this says
*when*.

It does **not** re-read the seed to check the fabric has not changed. One
session would do it, and it was tempting. But "carry on from what I had" is
what was asked for, and a resume that silently re-reads is a resume that
behaves differently depending on how much changed - better that it does
exactly one thing and says how old that thing is.

## Decisions inside the decision

**A continued run is a new run.** It is saved under its own id and the plan it
came from is left alone. `drift` compares a run against the one before it, so
a continue that overwrote its own starting point would destroy the history it
exists to produce.

**Continuing a finished run is allowed.** Refusing would make the flag mean
"only after a crash" rather than "carry on", and somebody unsure whether a run
finished should be able to ask without it being a mistake. With nothing left
to do it opens no sessions and says so.

**A different seed is refused.** A plan is a walk out from one switch.
Continuing it from somewhere else merges devices whose distances were measured
from a point they were never measured from.

## Two bugs the tests caught while this was written

Worth recording, because both are the kind that pass review by eye.

The plan being continued **shares its `Device` objects** with the run
continuing it - interning does not copy. So counting "devices carried over"
after the waves had run counted the ones this run had just read as well, since
reading one mutates the object the old plan is holding. The set is taken
before the first session now.

And `spoken` had no unit above minutes, so a plan from 2020 was `3652645m`
old. It does hours and days now, two units at most, which also improves the
time budget's readout.
