# 0031 - BOSS and Junos are read, each labelled with the evidence behind it

**2026-12-07**

**Amends [0011](0011-platforms.md).** 0011 named three platforms and shipped
one, because the other two had no captures. This says what changed, what each
of them can now read, and - the part that matters on a plan - how far each one
should be trusted.

## Context

0011's decision for BOSS was "read, once the parsers are in fabric-weft. Until
then BOSS devices appear on the map through their neighbours' LLDP, as 0005
nodes", and for Junos "read: identity, interfaces, LLDP, routes per VRF". Both
were blocked on the same thing: 0010 forbids invented command output, 0017 and
0024 forbid netmapper writing parsing of its own, and fabric-weft had parsers
for Fabric Engine only.

Asked when the other two families would get their captures, the owner's answer
was to base BOSS and Junos on the other projects in their git and on vendor
output, and - separately - to give netmapper a mode that touches Fabric Engine
devices only, because Fabric Engine is where we are as sure as it gets what the
tool does. That second half is [0028](0028-what-one-run-may-touch.md)'s
`--fabric-engine-only`. This record is the first half.

The evidence turned out to be of two quite different qualities, and that
difference is the whole content of this decision.

**BOSS: real captures, from work.** switch-migrator has been reading production
ERS switches for months, and `switch-migrator/tests/fixtures/ers/` holds real
output of five commands - `show sys-info`, `show interfaces`, `show mlt`,
`show lldp neighbor`, `show ist`. Its own decision 0006 records where they came
from: "from work (user)". Those five files are now fabric-weft's
`tests/fixtures/ers-7.9-work/`, with golden JSON, and netmapper's tests replay
that folder exactly as they replay a Fabric Engine lab.

**Junos: documentation, and nothing stronger.** There is no Junos output
anywhere on this machine - not a capture, not a transcript, not a saved run. The
owner's own `netcheat` documents the SRX commands this team uses, checked against
the vendor's pages, which is what a *command* is; it prints no output. So the
Junos parsers were written against the sample output on Juniper's CLI reference
pages, copied character for character into fabric-weft's
`junos-doc-derived*/` fixtures with the page recorded for each file. That is
the precedent `doc-derived-9.x` set for 9.x shapes and that fabric-weft's 0031
set for `Platform.JUNOS` itself, whose profile is `verified=False` and says so
in every live session's `setup_warnings`.

## Decision

### Three platforms, registered in confidence order

`platforms.PLATFORMS` is `(FabricEngine(), Boss(), Junos())`. The order is the
order `identify` tries them in and it is also the order of how much we know.
They recognise themselves in words that do not overlap: `voss` / `vsp` /
`fabric engine`, `ethernet routing switch`, `junos` / `juniper`.

`ethernet routing switch` is the long phrase on purpose. `ers` matches the
middle of `VERSION`, and a Juniper EX calls itself an `Ethernet Switch` in its
own LLDP system description - either shortcut would have matched the wrong
family on real text.

### BOSS - `platforms/boss.py`, five commands, real captures

Fills in: name, model, software release, uptime; every front port with its
admin and operational state, its speed and the MLT it is in; every MLT with its
name and members; LLDP neighbours; and the SMLT partner from `show ist`.

Left empty, because an ERS has none of it: SPB system id, nickname, area,
I-SIDs, services, VRFs, serial number, chassis MAC, port media, port
description. **A plan that shows those blank on an ERS is correct**, and that is
the single most important sentence in this record.

Three commands are deliberately not run:

- **`show running-config`** is the only place BOSS prints the operator's port
  names, and it also prints RADIUS keys and SNMP community strings in the clear.
  netmapper's artifacts get mailed ([0019](0019-transportable-output.md)). Port
  descriptions stay empty; the keys stay on the switch.
- **`show mac-address-table`** is [0022](0022-no-mac-table-in-the-snapshot.md)'s
  volatile table. `find` reads it live.
- **`show vlan`** has nothing to attach to: the service layer is I-SIDs (0025),
  and a platform VLAN on an access switch is not one.

`show smlt`, `show slt` and `show lacp` have no capture behind them anywhere, so
an ERS bundle's `smlt` is `false` and its `lacp_up` is `None` - **unknown, not
no**. `show ist` still names the partner, which is what puts both halves of a
pair on the plan: the claim goes in as `Source.VIST` tagged `vist`, because an
ERS IST and a Fabric Engine vIST are the same relationship (these two switches
are each other's partner) over a different transport, and the `vist` tag is what
makes `collect` record the pairing.

### Junos - `platforms/junos.py`, three commands, documentation only

`show version`, `show interfaces terse`, `show lldp neighbors`. Fills in: host
name, model, release; the front ports and their state; every IP address the box
holds, which is what lets another node's next hop resolve to it; LLDP
neighbours.

Role comes from the model string the box prints - `srx*` and `mx*` are routers,
`ex*` is an access switch, **anything else is `UNKNOWN`**. There is sample
output for those three and none for the rest, and a role guessed from a product
letter is a guess on the plan.

Three things need saying about what this platform does to its own output, because
each one would otherwise be a wrong plan rather than a missing one:

1. **Only sockets become ports.** `show interfaces terse` lists everything the
   kernel has - `dsc`, `gre`, `ipip`, `irb`, `lsi`, `mtun`, `pimd`, `tap`,
   `vtep`, `lo0`, `st0`, the aggregates, and one row per logical unit. A port is
   a name of the form `ge-0/0/0` (channels included: `t1-0/1/0:0`) or a
   management port `fxp0` / `em0`. Everything else is configuration on a port or
   no port at all.
2. **Three kinds of address are refused.** Loopback and unspecified addresses,
   because every Junos box has `127.0.0.1` and the first one read would collect
   every next hop pointing at it; the reserved loopback units `lo0.16384` and
   `lo0.16385`, because Junos's own internal addresses there include `10.0.0.1`
   and `10.0.0.16`, which are perfectly plausible addresses of something else in
   a real network; and anything that is not `inet` or `inet6`, because an `iso`
   NET address and a `tnp` id are not addresses anything routes to. What is left
   still includes a chassis cluster's `fab0` and its internal control links -
   those are real addresses the box answers on, and no rule here can tell them
   from a production interface.
3. **An LLDP neighbour on `xe-3/0/4.0` is recorded on `xe-3/0/4`.** Junos reports
   the logical unit; the physical layer has the port.

**`bundles` is empty on a Junos node**, and that is a model limitation rather
than a gap in the output. A `Bundle` on the plan is an MLT *number*; a Junos
aggregate is a *name*, and on the chassis cluster in the vendor's own sample
`reth0` and `fab0` would both be bundle 0 on one device. Inventing ids to fill a
column is worse than an empty column. The membership is not lost - `aenet -->
reth0.0` on a member port and the Parent Interface column of
`show lldp neighbors` both say it, and both are parsed - and a named bundle needs
a change to `model.Bundle`, which is a decision of its own.

**`show route` is not run**, which supersedes the "routes per VRF" half of
0011's Junos line. A plain `show route` on an SRX carrying a BGP feed is tens of
thousands of prefixes; the documented samples for it are almost all MPLS, MVPN,
`extensive` and single-prefix variants rather than a plain multi-table listing;
and a routing-table parser written from that would be the least trustworthy code
in the tool sitting on the largest output. So a Junos node contributes nothing to
the routing layer. The links to it still come from both ends' LLDP, and a fabric
node's next hop into it is still a route hint from the side that *was* read
properly.

### Parsers stayed in fabric-weft, and the registry had to change shape

Eight new parsers live in `fabric_weft.parsers.ers` and
`fabric_weft.parsers.junos` (fabric-weft PR #4, its decision 0032). netmapper
imports them and writes no parsing, as 0017 and 0024 require.

Writing them turned up a defect in the library that is worth knowing about here:
`fabric_weft.parse(command, text)` is keyed on **command text alone**, and
`show sys-info`, `show mlt`, `show lldp neighbor` and `show interfaces` all exist
on more than one family with completely different output under them. So those
parsers are exported by name rather than registered, and `parse()` stays the
Fabric Engine dispatcher. Nothing netmapper does changes: it has always called
parsers directly.

## How far to trust each platform

This is what a reader of a plan needs, and it belongs in the reference
documentation as a table:

| Platform | Evidence | Trust a finding about it? |
|---|---|---|
| Fabric Engine / VOSS | Real production and lab captures, twenty-five fixture folders, a four-node lab with adjacencies, SMLT, I-SIDs and a VRF | **Yes.** This is the family the tool is for. |
| BOSS / ERS | Real work captures of five commands on production switches, via switch-migrator | **Yes, for what it reads.** The gaps are known and listed above; what is on the plan came off a switch. |
| Junos | Vendor documentation only. No Junos box in this estate has been read through this code | **Read it, do not act on it.** The mapping is tested; whether it matches this estate's SRXes is unknown. |

## What is still open, and is not this record's to close

**Closed on 2026-12-07 by 0032**, along the first of the two lines this
section ends with. The reasoning below stays as it was written.

**A non-Fabric-Engine device is still dialled with the Fabric Engine profile.**
`collect._dial` opens the session before `_identify` asks `show sys-info`, and
it passes no `device_type`, so every session opens as `voss`: netmiko driver
`extreme_vsp`, paging `terminal more disable`, `enable` first, and no patient
login. On an ERS that misses the `Enter Ctrl-Y to begin` ritual BOSS needs; on a
Junos box the paging command and `enable` are both wrong, and `show sys-info` is
not a command at all, so such a device is recognised in practice only through a
neighbour's LLDP system description.

So in this release the two new platforms are complete and correct about output
they are given, and the path that *gives* them that output is not yet theirs.
Closing it means either dialling a platform the inventory or LLDP already
suggests, or trying profiles in order on a failure that is not an authentication
failure - and a retry loop against 150 devices under a person's own account
([0021](0021-personal-credentials.md)) is exactly the thing to design on
purpose rather than add in passing. `collect.py` and `dial.py` were being
reorganised in another session while this was written, which is the other reason
it is not done here.

**`--fabric-engine-only` stays as 0028 wrote it.** It skips these two platforms
by design, which is what it is for. If it ever becomes a trust setting rather
than a family filter - `--trusted-platforms-only`, say, letting BOSS in and
keeping Junos out - that is a decision for whoever has the first real Junos
capture in hand, not a rename to do now.

**The first real Junos session replaces the fixtures and keeps the tests.** It
should confirm: that `juniper_junos` is the right driver for an SRX here, that
`set cli screen-length 0` is accepted in operational mode, that
`show interfaces terse` and `show lldp neighbors` print the columns the
documentation prints, and that the model string of this estate's boxes starts
with `srx`. Until then the Junos row of the table above stays as it is.

## Consequences

An ERS access switch is now a read node with its ports, its bundles and its
neighbours instead of an 0005 evidence node - which was 0011's intent for it all
along, and is a real change to how much of this estate a plan covers.

A Junos node is a read node whose every field came from a parser nobody has
checked against the real thing. That is honest only because it is written down
here, in the module's own docstring, in the plan's platform column, and in the
`setup_warnings` the session layer attaches to the run. The day somebody treats
a Junos finding as a fact, this record is what they should have read.
