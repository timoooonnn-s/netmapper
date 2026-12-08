# 0032 - Dialling knows which platform it is dialling

**2026-12-07**

**Closes the gap 0031 recorded.** Supersedes nothing: 0031 stands, and its last
section said this was `collect`'s to fix, not a platform's.

## Context

0031 added BOSS and Junos, and ended with the one thing it could not do from
inside a platform module:

> A non-Fabric-Engine device is still dialled with the Fabric Engine profile.
> `collect._dial` opens the session before `_identify` asks `show sys-info`, and
> it passes no `device_type`, so every session opens as `voss`.

Two separate problems hid in that sentence.

**The probe was one command, and it belonged to one family.** `show sys-info` is
how Fabric Engine and BOSS introduce themselves. It is not a Junos command at
all, so a Junos box answered the only question discovery knew how to ask with a
syntax error, no platform recognised itself in it, and the device landed on the
plan unread - correct under 0005, and useless to the person who wanted it drawn.

**The profile was a guess, and it was never revisited.** A netmiko profile is
not decoration: it carries the driver, the prompt pattern, the paging command
and whether there is an `enable` step at all. VOSS's are not an ERS's and
certainly not Junos's. Even once the banner named the family, the session the
banner arrived on was still the wrong session to read it through.

## Decision

**Each platform carries its own probe.** `Platform.probe` joins `key` and
`netmiko_device_type` on the protocol: `show sys-info` for Fabric Engine and
BOSS, `show version` for Junos. A probe's answer is offered to *every* platform
rather than only the one whose probe it is, because an ERS names itself in
Fabric Engine's probe and that is a round trip saved.

**The profile is chosen from what is already known, for free.** In order:

1. a platform already established on that device,
2. the system description a neighbour gave us over LLDP,
3. Fabric Engine, which is what this estate is made of and `PLATFORMS` puts
   first.

An address or a host name is deliberately not on that list. A naming convention
is somebody's habit, and acting on it would be a guess dressed as evidence.

**The other families' probes are asked in the session that is already open.**
A command on an open session is cheap; a login is not. So a box nobody described
is probed once per family - at most three commands, deduplicated by command text
- before anything is concluded.

**A wrong guess costs exactly one more login, never two.** When the platform the
probes named wants a different profile than the session was opened with, that
session is closed and one more is opened with the right one. There is no third:
the platform that answered is taken at its word.

**A reopen is a session and is counted as one.** It is taken from the same
`max_sessions` budget as any other (0028), under a lock, because `_read` runs in
worker threads. A run with no room left recognises the box and leaves it `SEEN`
with a finding that says the limit is why - the same answer any other device
gets when the budget runs out, rather than a session nobody authorised.

**`--fabric-engine-only` opens Fabric Engine sessions and nothing else.** That
mode's promise is about the login, not only about the reading, so it never dials
another profile however a neighbour described the box, and it never asks the
other families' probes: one command, and a box it does not want is declined
before it is read.

## Consequences

- A Junos or an ERS box reached by discovery is now **read**, not merely
  recognised. The Junos path still rests on documentation rather than captures
  (0010, 0031), and the trust table in the README still says so.
- A box nobody described costs up to two extra commands, and a mis-guessed
  family one extra login. Both are bounded and both are visible: the reopen
  prints a line, and the probe that failed is a problem on the device.
- `_Memo` is per session, so a reopened session re-asks the identity command
  rather than carrying over an answer the wrong driver produced. That is the
  point, not an oversight.
- Tests assert the profile each session was opened with, not just who was
  dialled: `Estate.profiles` records it. "Dialled the right box the wrong way"
  was invisible before and is now a failing test.
