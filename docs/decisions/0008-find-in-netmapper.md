# 0008 - `netmapper find` lives in this repository

**2026-11-30**

## Context

The locate feature - given a host name, MAC or IP, say which switch and port an
end device is on - needs exactly what discovery already collects: SSH sessions
to the same devices with the same credentials, FDB and ARP tables, and the
fabric's own view. The user chose to keep it in netmapper rather than start a
second tool.

In SPB this is better than a plain MAC search. The FDB's `TUNNEL` column names
the remote BEB that a MAC was learned behind, so a MAC that is `learned` on a
front port with no tunnel is on *this* switch, and one with a tunnel points at
the node to ask next. `show i-sid mac-address-entry` covers MACs inside L2 VSNs.

## Decision

`netmapper find <host name | MAC | IP>` is a subcommand of netmapper, sharing
the collection layer, the credential prompt and the bundle. It answers against a
stored run where that is enough, and goes to the devices when it is not.

The answer is the access port, the switch, the VLAN or I-SID, and the path
through the fabric - with the evidence for each step.

## Consequences

One tool to reach for during an incident, and one place where the SSH and
fabric-weft layer is maintained.
