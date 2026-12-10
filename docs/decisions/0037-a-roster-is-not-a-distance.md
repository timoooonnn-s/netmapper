# 0037 - A roster is not a distance

`--depth 1` read two hundred switches.

The seed was a fabric member. Stage 1 reads the IS-IS link-state database, which
names every other member of the fabric in one go (0006). Each of those members
was then filed as "one hop out" - because the seed is at zero and the seed is
what mentioned them. `--depth 1` let all two hundred through, and they were all
dialled.

Nothing about that is what an operator means by one hop.

A roster states **membership**. It says these boxes are in this fabric with me.
It says nothing whatever about how far away any of them is: a member on the
other side of the estate and a member in the next rack appear in it identically.
Treating "named in the database" as "one hop" was a hop count made up out of
nothing, and then enforced as if it were measured.

## What we do

A fabric member gets **no hop count from the roster**. Distance comes from a
real adjacency - an IS-IS adjacency, or an LLDP neighbour - or it stays unknown.
An IS-IS adjacency never creates a node (the roster already named everyone) but
it does settle distance, because it is the strongest statement there is that two
boxes are cabled together.

Then:

- With no `--depth`, a member at unknown distance is read. The whole fabric from
  one login is what 0006 is for and it stays the default.
- With `--depth N`, "I do not know how far" is further out than was asked for,
  so it is not read. It is still named, nicknamed, placed in its area and drawn,
  from the roster, for free.
- `--no-fabric` (and `--scope seed`) takes the roster without dialling anybody
  in it.

0006 exempted fabric members from the hop limits. That exemption was right about
`--expand-hops`, which bounds how far to wander on LLDP and has nothing to say
about the fabric, and wrong about `--depth`, which is somebody saying how far
they want this to go. `--depth` now binds everything.
