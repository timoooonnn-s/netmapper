# 0002 - SSH only, no SNMP

**2026-11-30**

## Context

The first design used SNMP (sysDescr/sysObjectID) for fingerprinting and a
generic SNMP plugin as the fallback for unknown devices. Asked whether SNMP is
actually available and permitted on the fleet, the user answered "a maybe", and
said to focus on SSH.

The SNMP code was also the least verifiable part of the tool: `pysnmp` is a
third dependency with a shifting API (the first implementation carried
compatibility shims for three different module paths), and nothing in it had
ever run against real hardware.

## Decision

SSH via netmiko is the only transport for reading devices. ICMP (one system
`ping`) stays, as the cheapest way to tell "down" from "up but not readable".
`pysnmp` is removed.

Fingerprinting no longer uses netmiko's `SSHDetect`, which cannot identify
Fabric Engine anyway and costs a second login per device. Instead: connect once
as `extreme_vsp` and read `show sys-info`. Its `SysDescr` identifies Fabric
Engine, BOSS and the rest; a device that answers something else is re-tried with
the platform its banner or `SysDescr` suggests.

## Consequences

One login per device instead of two, which halves the authentication noise a
discovery run leaves in the logs. Devices without SSH access are not silently
dropped - see 0005.

SNMP can come back later as an additional source behind the same collector
interface, if a device class turns up that only speaks it.
