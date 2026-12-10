# 0028 - What one run may touch, and saying so first

**2026-12-07**

**Tightens [0012](0012-scale.md)** (scope is a flag, not a
cap) and **narrows [0011](0011-platforms.md)** into a mode that
survives other platforms arriving.

## Context

The owner's words, asked for nothing but honestly: *"I'd love to be able when
entering a seed device to specify how far away it should move max. When I let
it run freely in my network, it will take hours and hours, maybe even loop
somewhere and never stop (this is what I am scared of right now)."* And, of the
500-session ceiling: *"way too much imo"*.

Two of those three fears were already answered and one was real.

**It cannot loop.** Every device is interned in one `Index` by system id,
address, name and MAC; only a `SEEN` device is ever dialled, and reading it
makes it `READ`. A cycle in the network is a cycle in the graph, not in the
crawl. That was true before this record and is worth writing down, because
"maybe it loops" is unanswerable from the outside.

**Distance was already there** - `--depth N` - and nothing said so where
somebody frightened of a long run would look.

**The ceiling was real.** 500 sessions at four at a time, on a network nobody
has measured, is hours. Worse, the walk that gets there is the LLDP expansion:
the fabric is bounded and known (0006 - one login names every member), while
"every bridge and router my neighbours can see" is bounded by the size of the
company.

## Decision

Three gates, and the run says all of them out loud before it opens a session.

**`max_sessions` falls from 500 to 200.** The estate is 150+ nodes (0012), so
200 leaves room for one that grew and not for a crawl that got loose.

**`expand_hops`, default 2.** How far past the seed the LLDP crawl may wander.
**The fabric is exempt**: its members come from the roster, so reading all of
them is bounded whatever the diameter, and a limit meant to stop a crawl must
not quietly cut the thing the tool is for - a plan of the fabric cannot depend
on which switch you started from. `--depth`, when given, still caps everything
including the fabric, because that is somebody asking on purpose.

**`--fabric-engine-only`.** Fabric Engine is the family netmapper is sure of.
In this mode a device whose LLDP description names something else is never
dialled, and one that turns out to be something else is left after the banner,
before any other command runs. It stays `SEEN`, not `FAILED`: we chose to stop,
which is not a fault of the device. This is 0011 turned from a limitation into a
switch, so that the day BOSS and Junos arrive, a person who trusts only the
Fabric Engine part can still have exactly that.

**And it says so.** `plan` prints its bounds on stderr before the first
session - the session cap, the workers, the pacing, the hop limits, the mode -
and then one line per wave while it runs, ending with how many devices it read
in how many sessions. A sweep is minutes of silence otherwise, and silence and
a hang look the same.

## Consequences

- A default run on an unknown network now stops two hops past the seed instead
  of walking until it runs out of ceiling. Anyone who wants the old behaviour
  asks for it: `--expand-hops 99`.
- What a gate left out is still on the plan as an `out-of-scope` finding naming
  the devices and the reason, which is 0012 and does not change.
- `max_sessions` and `expand_hops` are both `netmapper.toml` keys, because they
  are properties of an estate. `--fabric-engine-only` is not: it is a property
  of one run, and a standing default would silently drop half a plan the day
  another platform lands.
- The progress lines go to stderr, so `netmapper plan | something` is unchanged.

---

**Amended by [0039](0039-one-way-to-say-a-thing.md).** `--fabric-engine-only`
is gone: `--dial-only` is the limit that says which boxes this tool may log in
to. `--no-expand` is gone too, in favour of `--expand-hops 0`, which is the
same bound said once - and said in the gate that records what it refused, which
the boolean did not do.
