# 0005 - A device that cannot be read is still a node, with its evidence

**2026-11-30**

## Context

The user's first requirement: seed one switch, expand outward, "and also see
devices it can't really put together - for example sees the port is up, checks
the MAC, sees a pattern and the vendor but nothing more". No calls out to the
internet are permitted.

The first implementation turned such devices into `stub` nodes labelled by a raw
MAC address, which says nothing useful in a terminal at 3 a.m.

## Decision

A device that is seen but not readable becomes a node carrying what is known and
where each piece came from: the neighbour and port that saw it, its chassis MAC,
its LLDP system name and description if it sent any, the addresses ARP has for
it, and a vendor resolved from the MAC prefix.

Vendor resolution is offline. netmapper ships a curated prefix table covering
the hardware that actually turns up in this fleet - Extreme, Avaya/Nortel
legacy, Juniper, Cisco, HP, Dell, VMware, the phone and printer ranges - and
reads a local IEEE OUI file instead if one is configured. No lookup ever leaves
the host.

Each node says why it is on the map: `lldp`, `fabric`, `arp`, `fdb`, `ping`.

## Consequences

Nothing on the map is unexplained, and nothing claims more than its evidence
supports. The prefix table is data in the repository, reviewable, and wrong
entries are a one-line fix.
