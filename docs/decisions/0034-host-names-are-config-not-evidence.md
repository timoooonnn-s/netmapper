# 0034 - Host names are configuration, not evidence

**2026-12-08**

Supersedes nothing. 0032 said a host name is never evidence and netmapper acts
on none; this says what it *may* do with one, and where that is written down.

## Context

Two things were asked for together, and they turn out to be the same mechanism.

**"I want to see every network device around, even the ones the crawl does not
go through - just to get an idea where in the network I am."** A plan already
carries them: every LLDP neighbour of every device that was read is on it, with
the evidence for it (0005). What it did not carry was any idea *what they are*.
A hundred devices nobody logged in to were a hundred grey boxes in the bottom
row, because `Role` only ever came from a device's own output.

**"I don't want the tool to go rogue in my network."** The limits that existed -
`--depth`, `--expand-hops`, `--no-expand`, `--area`, `--site`, `max_sessions` -
are all about *how far*, which is a guess about distance standing in for a
statement about ownership. None of them can say "that is the firewall team's
box, stay off it", which is the sentence an operator actually has.

Both are answered by the thing this estate already has and this tool was
ignoring: a naming standard. `??-??-s00-??*` is a switch here. `fw-???-???*` is
a firewall. That is not something netmapper can discover, and it is not
something that should live in its source code either - it changes when the
estate changes, and the person who knows it is not the person who builds this.

## Decision

**One pattern dialect, in the config file, for the whole file.** The dialect is
the one naming standards are written in, not fnmatch: `?` any character, `x` any
letter, `0` any digit, `*` anything, `\x` a literal. It is matched against the
whole name, against the short name, and - for a pattern with no separator in it -
against each segment, so `s00` means "something with an s-and-two-digits
segment" without having to spell out the rest of the name. `[[site]]` moved onto
it too: two dialects in one file is worse than the slightly wider matching one
of them now has.

**`[roles]` says what a name probably means.** Four classes - switch, router,
firewall, loadbalancer - each a list of patterns, first match wins. A guess
fills a role that is still `UNKNOWN` and **never** overwrites one a device gave
about itself. It is recorded as `Source.NAME`, which is deliberately the weakest
source in the model, below "it answered a ping": every other source is something
on the network saying something, and this one is a convention somebody follows.
On the plan it is drawn with a `?` after it - `firewall?` - and the legend says
what the mark means, because a plan that draws a convention as a fact is the
thing 0005 exists to prevent.

**`[dial] only` and `never` say who may be logged in to.** Name patterns, in the
file, because they are about identity rather than about one run: which boxes on
this estate are and are not ours to touch. `never` beats `only`. A flag -
`--dial-only`, `--never-dial` - adds to the file's lists and there is no flag
that removes from them: a limit written down for the estate is not for one run to
drop.

**The name gates bind the fabric; every other limit does not.** A fabric member
is exempt from hop limits on purpose (0006): one login names all of them, so
reading the fabric is bounded whatever its diameter, and a limit meant to stop a
runaway crawl should not cut the thing the tool is for. A name on `never` is not
that kind of limit. It is somebody stating a box is not theirs to log in to, and
"except inside the fabric" is not an answer to it.

**`--through PATTERN` is a direction, and is a flag only.** A device is read if
it, or anything between it and the seed, matches - so "expand toward the other
data centre and nowhere else" is one argument. It is deliberately not a config
key: a direction is true of one run and never of an estate, and a stale one in a
file would quietly truncate every run after the day it was written. The seed is
left off the path it asks about, because everything is reached through the seed
and a gate that always opens is not a gate.

**`depth` is a config key as well as a flag**, and so is `expand_hops` already.
`--depth` wins. `depth = 0` is a real answer and now parses as one: read the
seed and nothing else, which still names every fabric member from the roster and
every neighbour over LLDP. That is the tightest useful run there is and it is the
answer to "where am I" - one login.

**Nothing here changes what is drawn.** A device a gate kept netmapper out of is
on the plan exactly as before, from what its neighbours said, and the
`out-of-scope` finding names the line of config that did it. Scope is a flag,
not a cap (0012), and that now includes the gates in the file.

## Consequences

- `names.py` is the one place host-name guesswork lives, and it is quarantined
  there: nothing in it can pick a netmiko profile or contradict a device, which
  is 0032 still holding.
- `SCHEMA_VERSION` is 3: `Role` gained `firewall` and `loadbalancer`, `Source`
  gained `name`. Field names did not change, so an older snapshot still loads.
- `[[site]]` patterns match slightly more than they did: `x` and `0` are no
  longer literal there either. Site resolution is first-match-wins over a
  written order and falls back to the name's own segments, so the blast radius
  is a label on a group. It is called out in REFERENCE.
- A device is placed in the tree the first time it is heard of, not the last.
  Hops and the `--through` path are written once together, which they had to be:
  the seed's own neighbours report the seed straight back, and under the
  previous `setdefault` the seed acquired a parent and the path to everything
  ran in a two-node circle.
- The example config ships with `[dial] only` set to switches, because that is
  where the estate's knowledge is best. Widening it is a line in a file, which
  was the point.
