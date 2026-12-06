# 0022 - ARP and FDB are read live by `find`, never stored in a plan

**2026-12-06**

## Context

0007 cut end devices from the map and sent them to `find`, and said that ARP and
FDB would still be collected - just not drawn. Writing the collector made the
cost of that plain.

A MAC table is the fastest-moving thing on a switch. A laptop moves ports
between two sips of coffee; a phone roams; a VM lands on another host. Reading
every FDB and ARP table across 150 nodes also multiplies the session work by
four or five, on tables with tens of thousands of rows, for data whose whole
value is that it is true *now*.

And a stored MAC table is worse than none. Somebody runs `find` on Thursday
against Monday's plan, gets port 1/14 of the wrong access switch, and goes and
unplugs a cable. A tool that cannot answer is annoying; a tool that answers
confidently and wrongly costs an outage and, after that, nobody's trust.

## Decision

A plan carries no ARP and no FDB. `collect` does not run `show ip arp`,
`show vlan mac-address-entry` or `show i-sid mac-address-entry` at all.

`netmapper find` reads them live, every time, from the devices it needs and no
others: it follows the FDB's own `TUNNEL`/remote-node pointer across the fabric
rather than sweeping the estate. The stored plan is used only for what barely
changes - who the devices are, how to reach them, and how they are connected.

This narrows 0007: the data still belongs to `find`, but it is not collected at
plan time. 0007's ruling on the map itself is unchanged.

## Consequences

- `find` needs a session even when a plan is on disk. That is the honest cost of
  an answer that is right.
- A plan run is markedly shorter, and the snapshot is a fraction of the size.
- `find` is bounded: a handful of sessions along one path, not 150.
- Two of section 7's findings (a MAC seen in two places, an address with two
  MACs) cannot be computed from a snapshot. They are not implemented, and
  `rules.NOT_YET` says why rather than leaving a gap nobody can explain.
