# 0025 - The snapshot carries I-SID service bindings

**2026-12-07**

**Narrows [0022](0022-no-mac-table-in-the-snapshot.md) in the other direction:**
0022 said what the snapshot does not keep, and this says what it does.

## Context

DESIGN section 7 promises seven fabric findings. Four were written. Three were
not, and `rules.NOT_YET` named them because the snapshot did not carry their
input: an adjacency up with no I-SID on the link, a VLAN/I-SID binding two
nodes disagree about, and a VRF whose routes point where its peers' do not.

Writing them down as a gap was the right call at the time. Looking at what
discovery actually reads was overdue, and it changes the answer: netmapper has
been running `show i-sid` on every Fabric Engine node since the rebuild, and
fabric-weft parses the whole table - the I-SID, its type, its name, the VLAN it
is bound to, the ports bound to it with their customer VLAN tags, and the MLTs.
`collect` used all of that to decide one thing (BEB or BCB, from whether
anything is attached), reduced it to `device.isids`, a tuple of numbers, and
threw the rest away.

So two of the three rules were not missing their input. They were missing a
field on the model.

## Decision

A `Service` per I-SID on each device, in the snapshot: the number, the kind
(`CVLAN`, `ELAN`...), the name, the VLAN it is bound to here, and the ports and
MLTs attached to it here. `device.isids` stays as it was, because the layers
and the renderers read it and a count is what a box on a plan has room for.

**This is configuration, not endpoint data.** It says a port is in a service;
it never says what is plugged into that port. 0007 and 0022 rule out the ARP
and MAC tables because those are a record of who was where at one moment, they
age out in minutes, and a plan is not a monitoring system. A VLAN-to-I-SID
binding is none of those things: it is what somebody configured, it is the same
today as it was last month unless a person changed it, and it is exactly what
`drift` is for.

**What the customer VLAN tag on a port binding is not worth.** It is dropped.
No rule reads it, and it would put a row per port per service on every device
in a snapshot that is already 700 KiB at estate size.

Two rules follow from it:

- **`vlan-isid-disagreement`** (critical, both directions): one VLAN bound to
  two different I-SIDs, or one I-SID bound to two different VLANs. This is the
  fault nobody sees from one switch - each node is internally consistent, its
  own `show i-sid` looks right, and the service simply never joins up.
- **`service-attached-on-one-node`** (info): a service two or more nodes carry
  with something plugged in at exactly one of them. A service attached nowhere
  is deliberately left alone: that is unused configuration, a much milder
  thing, and it is also what every platform-reserved I-SID looks like
  (onboarding, FAN), which would be pure noise.

## Consequences

- `rules.NOT_YET` is down to one: the VRF comparison, which needs per-prefix
  routing tables from every node - a different and much heavier snapshot than
  this one.
- "An adjacency up with no I-SID on the link" is removed from `NOT_YET` rather
  than implemented, and DESIGN section 7 says why: on SPB an I-SID is bound at
  the edge and rides the whole fabric, so no link carries a particular service
  and nothing a switch reports says otherwise. `service-attached-on-one-node`
  is what that concern looks like in data that exists.
- `--anonymize` replaces service names. An I-SID number is topology and stays;
  a service is as often named after the customer, the floor or the project that
  paid for it, which is the reason the flag exists (0019).
- `drift` reports a rebound VLAN and a service that gained or lost ports. Both
  are invisible in the I-SID count, which was all drift could see before.
- The `show i-sid` step is unchanged - this costs no extra command, no extra
  session and no extra second on a run. It was already being read.
