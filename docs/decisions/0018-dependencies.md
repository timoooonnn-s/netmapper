# 0018 - Dependencies are what is already proven here

**2026-12-06.** Supersedes 0003 (standard library, netmiko, fabric-weft).

## Context

0003 went standard-library-only on the strength of one remark - that `networkx`
could not be guaranteed on the work server - and treated that as a rule about
dependencies in general.

That was an over-reading. switch-migrator pins `netmiko`, `paramiko` (held below
4.x, because 4.x dropped the ssh-dss host keys old ERS gear still uses),
`PyYAML`, `rich` and `openpyxl`, all installed from the internal mirror and all
already deployed on that server.

So the constraint was never "standard library". It is "nothing new to get
approved".

## Decision

netmapper may use any dependency already proven in this estate, and nothing
else. Today that means `netmiko`, `paramiko`, `PyYAML`, `rich`, `openpyxl`,
`fabric-weft`, and the runner library of 0017. A dependency outside that list
needs a reason written down here first.

`networkx` stays dropped - not for purity, but because it is not in the estate
and the three graph algorithms needed (components, articulation points, bridges)
are about sixty lines of iterative depth-first search. `openpyxl` is available
but unused for now (0016).

## Consequences

The bundle carries netmapper, fabric-weft and the runner library; everything
else comes from the mirror, exactly as switch-migrator's does.

`paramiko` is pinned below 4.x for the same reason switch-migrator pins it. That
constraint is inherited, not rediscovered, and belongs in the runner library.
