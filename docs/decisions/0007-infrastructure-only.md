# 0007 - The map is infrastructure; end devices are a query

**Narrowed by 0022:** ARP and FDB are not collected at plan time either.

**2026-11-30**

## Context

The first implementation put end devices on the map: up to 30 ARP entries per
device plus every FDB port with five MACs or fewer. On a real access switch that
is hundreds of grey circles, which works directly against a quick overview.

Asked about it, the user wanted the map cut down to infrastructure, and raised a
better use for the same data: a tool that searches the fabric and says where an
end device is, by host name, MAC or IP.

## Decision

The map shows infrastructure only: switches, routers, firewalls, and the
unreadable devices of 0005 that sit between them.

FDB and ARP are still collected, because they are what locates an end device.
They feed `netmapper find` (0008), not the map.

## Consequences

A map that stays readable at 150+ nodes, and the end-device data put where it is
actually useful.

---

**Enforced by [0038](0038-a-plan-of-four-hundred-has-to-be-readable.md).** This
said end devices are on no layer; the renderer was drawing every LLDP-speaking
phone and printer as a node anyway, which is most of the boxes on an estate
plan. They are now a count on the port they were seen on, and nothing else.
`--with-endpoints` restores the old behaviour for a run.
