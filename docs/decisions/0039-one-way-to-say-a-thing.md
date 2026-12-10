# 0039 - One way to say a thing

Four flags came off `plan` in one go. Each of them was a second way to say
something the tool could already say, and every one of them cost more than the
convenience was worth.

## `--fabric-engine-only`

It did four separate things: gated on the LLDP description before the login,
gated on the identified platform after it, forced the netmiko profile to Fabric
Engine, and skipped the other families' probes. Four conditionals threaded
through the dialling path, which is the part of this tool that most needs to be
followable.

`--dial-only` is **not** the same mechanism - it matches host names, not
platforms, so an estate whose switches are not named to a convention is not
covered the same way. The call was the operator's and the answer was that the
name gates are enough. Forty lines of branching came out with it, and
`_profile_for` and `_identify` are now each one idea.

## `--no-expand`

Identical in effect to `--expand-hops 0`, but implemented as a separate boolean
that was checked in a different place - and that place was *before* the scope
gate. A device the boolean stopped was dropped with no `out-of-scope` finding at
all, so a `--no-expand` run gave no sign that there had ever been anywhere else
to go. 0012 says a scope limit is a flag and not a cap, and that what it left
out belongs on the plan. The boolean broke that quietly for as long as it
existed.

There is one limit now and it is enforced where every other limit is enforced:
by the gate that writes down what it refused.

## `--no-fabric`

Mine, added one turn earlier, and it should not have been. It existed because
`--scope seed` needed something to set. On its own it means "crawl LLDP but do
not dial the fabric's members", which is a sentence I could not find a real use
for. The option survives inside `Options`; the flag does not.

## `plan --anonymize`

`netmapper anonymize` (0038) does the same job afterwards, and afterwards is
when the question is actually asked. Two spellings of one word, with a
difference - one stored the real snapshot and rendered pseudonyms, the other
pseudonymises the snapshot too - that nobody would reliably remember. The verb
stays because it is the one that makes a copy somebody can hand over whole.

Removing it deleted `_to_show`, the `regroup`-on-render branch, and a helper
that existed to turn one flag off before passing the arguments on.

## Also

- `--scope site` refuses a seed whose name does not place it. It used to narrow
  to `unplaced`, which is the bucket for everything a name says nothing about:
  scoping to it means reading every oddly named box in the estate, which is the
  opposite of what was asked for.
- `_records`, `_note_skipped` and `_uptime` were byte-identical in all three
  platform modules. They live in `platforms/base.py`, next to `collect_steps`.
- Two functions rounded seconds into words slightly differently, one in `cli`
  and one in `collect`, which is how a run comes to promise `5m` and report
  `4m 60s`.
- The per-device progress counter was cumulative while its total was per wave,
  so a second login for a wrong profile (0032) could print `[5/4]`.
- A device the time budget never reached was printed as though it had been read
  in 0.0s, and its non-session was averaged into the estimate for the next wave.

## The rule

A second way to say a thing is not a convenience. It is a second implementation,
a second place for a bug, and a second thing to document - and the two
implementations drift, which is how `--no-expand` ended up skipping the finding
that `--expand-hops 0` writes.
