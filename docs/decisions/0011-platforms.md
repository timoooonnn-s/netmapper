# 0011 - Platforms in the first version

**Amended by [0031](0031-boss-and-junos-each-with-its-own-evidence.md):** BOSS
and Junos are read now, the Junos line's "routes per VRF" is not, and 0031 says
what evidence stands behind each family. The platform list below still holds.

**2026-11-30**

## Context

The first design carried six platform plugins. Asked which are real, the user
said: Fabric Engine is the main focus; "EXOS = BOSS, if that wasn't clear. No
actual EXOS"; reading BOSS and especially Juniper would be nice. FortiGate and
Check Point were not mentioned.

So the `extreme_universal` plugin was written for a platform that does not exist
in this network, and the FortiGate and Check Point plugins have never seen real
hardware and have no captures behind them (0010).

BOSS/ERS parsing already exists in migration-check, built from real work
captures. netmapper would be the third copy. The user chose to put it in
fabric-weft, the library both migration tools already vendor.

## Decision

- **Fabric Engine / VOSS** - full support, via fabric-weft. The flagship.
- **Juniper Junos** - read: identity, interfaces, LLDP, routes per VRF.
- **BOSS / ERS** - read, once the parsers are in fabric-weft. Until then BOSS
  devices appear on the map through their neighbours' LLDP, as 0005 nodes.
- **EXOS** - dropped. Not in this network.
- **FortiGate, Check Point** - dropped. Nobody asked for them and there is no
  capture to verify them against. The collector interface stays small enough
  that either comes back in an afternoon if a firewall needs walking.

## Consequences

Three platforms instead of six, each with evidence behind it. Anything else on
the map is an evidence node, which is honest about what the tool actually knows.
