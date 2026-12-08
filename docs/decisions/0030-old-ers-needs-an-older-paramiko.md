# 0030 - Old ERS gear needs an older paramiko, and the failure says so

**2026-12-07**

**Answers a question left open in `QUESTIONS.md`**, by reading what
switch-migrator already does.

## Context

`QUESTIONS.md` asked what to do about the paramiko version: switch-migrator
pins `paramiko>=3.4,<4` for old ERS/BOSS gear, and this machine has 5.1. The
owner's answer was to look at how switch-migrator connects to old ERS.

It appends, to the **end** of paramiko's process-wide preference lists, the
algorithms that old gear is the last thing on earth still offering: SHA-1 key
exchange (`diffie-hellman-group14-sha1` and friends), the CBC ciphers, and
`ssh-rsa`/`ssh-dss` host keys. Appending rather than replacing keeps modern
negotiation first, so a VOSS switch is unaffected; only a device that offers
nothing better falls back. It is idempotent, locked, client-side only, and it
warns when the paramiko build does not implement what it just tried to enable.

**That code is already here.** It came across with the rest of
switch-migrator's `connection.py` when the session layer was extracted, as
`fabric_weft.session.legacy.enable_legacy_ssh_algorithms`, and
`fabric_weft.session`'s SSH runner calls it itself when
`SshSettings.legacy_algorithms` is true, which is the default. netmapper
inherits the behaviour without doing anything, and should keep doing nothing:
SSH belongs to the session layer (0024).

**But it is inert on a modern paramiko.** Measured on this machine, paramiko
5.1 still implements the four CBC ciphers and **none** of the three SHA-1 key
exchanges, `ssh-rsa` or `ssh-dss`. There is nothing left to append. A library
that has removed an algorithm cannot be talked into offering it.

## Decision

netmapper adds no SSH behaviour and no pin. What it adds is one sentence.

A `ConnectionFailed` whose text looks like a negotiation failure - no matching
key exchange, host key or cipher, an incompatible peer - gets a clause naming
the real cause, **but only when the installed paramiko has actually lost those
algorithms**, checked against paramiko's own tables rather than against a
version number:

> this looks like gear that only speaks SHA-1 key exchange, and the installed
> paramiko no longer implements it: a host that must reach old ERS/BOSS needs
> 'paramiko>=3.4,<4'

The version question is therefore not netmapper's to answer. It is a property
of the host somebody runs it from: a jump host that must reach old ERS installs
`paramiko>=3.4,<4`, and one that only ever talks to Fabric Engine does not care.

## Consequences

- The failure is legible on the plan, where it already lands: an unreadable
  device keeps its reason in `device.problems` (0005), and that reason now says
  what to change.
- The check is a measurement, so this record does not rot when paramiko 6
  arrives, or if a distribution ships a build with the algorithms restored.
- If BOSS/ERS support lands and old gear has to be reachable from the same host
  as everything else, this becomes a packaging decision for that host, not a
  code change here. `fabric-weft[session]` deliberately does not pin paramiko
  down for everyone else's sake.
