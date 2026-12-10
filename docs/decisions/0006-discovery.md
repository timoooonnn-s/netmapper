# 0006 - Seed and expand, fabric membership first

**2026-11-30**

## Context

Asked whether to crawl or to read an inventory list, the user said crawling fits
the use case better, and confirmed that one SSH login to any fabric node is
enough: all fabric nodes are reachable from the jump host with the same
credentials.

In a Fabric Connect network, crawling hop by hop is the slow and lossy way to
learn what exists. `show isis lsdb` and `show isis spbm nick-name` on **one**
node already list every member of the fabric with its system id, host name and
nickname.

## Decision

Discovery starts from one seed and expands, in three stages:

1. **Read the seed.** If it is in an SPB fabric, take the whole member list from
   the IS-IS database in that one session. Those nodes are then connected to
   directly, not crawled towards.
2. **Expand by LLDP** from every node read, which reaches everything attached to
   the fabric that is not in it - BOSS stackables, Juniper, anything with LLDP.
3. **Record what is left** from FDB, ARP and the routing table as evidence nodes
   (0005), without expanding into them.

Edges keep the source that produced them and its confidence: IS-IS adjacency and
LLDP are authoritative, FDB and ARP are hints.

## Consequences

One login to one switch gives the full fabric inventory before any crawling
happens, which is what "quick overview in case of an issue" actually needs.

A network with no SPB degrades to stage 2 and 3, i.e. an ordinary LLDP crawl.

---

**Amended by [0037](0037-a-roster-is-not-a-distance.md).** The roster still
names every member from one login, and that is still what stage 1 is for. What
it no longer does is give those members a hop count: being in the database says
nothing about distance, and treating it as "one hop out" meant `--depth 1` read
a whole fabric. Members are exempt from `--expand-hops`, which bounds the LLDP
crawl; they are not exempt from `--depth`.
