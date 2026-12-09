# 0035 - The commands are a file, the labels are not

**2026-12-08**

Supersedes nothing. 0032 decided which profile dials a box and which probe
identifies it; this decides who owns the text of every command after that.

## Context

netmapper sends about thirty commands. Every one of them was a string in a
platform module, which means every one of them needed a release of this tool to
change - and the things that make a command wrong are not things this repository
knows about:

- **Software releases.** This estate spans a decade of ERS firmware and several
  VOSS trains. A table that prints one way on 9.4 prints another on 8.x, and a
  command one release tolerates another rejects.
- **Other people's expertise.** The Junos commands here were read off vendor
  documentation and have never run against a real box (0031). The firewall and
  load balancer teams know their gear and are not going to be sent a pull
  request. "Ask the person who knows, then edit a file" is the only workflow
  that ends with the right command in it.
- **Other vendors.** A fourth family is coming eventually, and the half of it
  that is vendor knowledge should not have to arrive through this repository.

What is *not* negotiable is the other half. `output["lldp"]` is handed to one
particular fabric-weft parser, so the **label** means one shape of output. A
label somebody invents is a round trip whose answer nobody reads.

## Decision

**A command is `(label, command)`, and only the command is configurable.** The
labels are declared by each platform in a `commands.Defaults`, which is on the
`Platform` protocol - a fourth platform cannot arrive without its commands being
in the catalogue, and therefore in the file. `commands.toml` overrides the text
by platform, by label and by release; everything it does not mention falls back
to what ships, so a line deleted from the file is a line that gets fixes.

**It is a second file, not a section of `netmapper.toml`.** They are owned by
different people and change for different reasons: `netmapper.toml` is this
site's names, limits and pace, and `commands.toml` is vendor knowledge that a
colleague who has never run netmapper may well be dictating. Both are in the
bundle's `SITE_FILES`, so an update never steps on either (0033).

**Release blocks, matched against what the box said about itself.** `[<platform>
.release."8.*"]` in the host-name dialect from 0034 - one dialect in both files.
This is what forced the one real change to how a platform reads a device:
**identity is run on its own, first**, and the rest of the commands are chosen
once the release is known. It costs no extra round trip - identity was always
the first command, and it is the same command the probe already ran, so the
session answers it from memory (`collect._Memo`).

**Every command is checked read-only, the shipped ones included.** It must start
with `show` or `display` and must not contain `;`, `&`, a newline, a backtick or
`$(`. netmapper has no code that could send a configuration command and the
session layer refuses one as well (0002); this is the third lock, placed on the
one door this decision opens. A parametrised test runs the guard over every
default, because a guard that has only ever seen configured input is a guard
nobody has checked.

What the guard cannot judge is secrecy. `show running-config` is read-only and
prints SNMP communities and RADIUS keys in the clear, and netmapper writes
artifacts people mail around (0019). No parser here asks for it and
`platforms.boss` says why; a file that asks for it anyway is the operator's
call, and the file says so.

**`netmapper commands` prints the lot, as a `commands.toml`.** Every platform,
every label, every command, marked with where it came from. It is valid TOML on
purpose: the quickest way to own one command is `netmapper commands >
commands.toml`, keep the line, delete the rest. It is also the answer to "what
does this thing actually run on my switches" without reading any source.

**`find`'s commands are in it too.** The ARP and the two MAC tables it reads
live (0008, 0022) were three constants in `locate`. They are commands sent to a
device, so they are in the catalogue and in the file like the rest.

**Nothing else about a platform is configurable.** Not the banner words that
recognise a family, not the netmiko profile, not the order commands run in. The
order is the platform module's business - identity first for the release, the
fabric-wide tables last - and a file that could reorder them could break the
thing release blocks exist for.

## Consequences

- A platform instance now holds a catalogue, so `PLATFORMS` is a default and
  `platforms(catalogue)` is what a run uses. One set per run, built before the
  first session: a typo in the file is an error before anybody logs in to
  anything.
- `probe` moved from a class attribute to an instance one. It is on the protocol
  either way, and it is the command most worth being able to correct: a family
  whose probe is wrong is a family netmapper cannot recognise at all.
- `fabric_engine._identity` split in two. `_sys_info` is the half that runs
  first and yields the release; `_identity` is the half that comes from the
  fabric tables and still runs after everything has been read.
- Adding a vendor is now explicitly two halves: a parser in fabric-weft plus a
  platform module here (code), and its commands (a file). `VERBS` already allows
  `display` so that Comware and VRP need no change to the guard.
- A command somebody overrides is pinned: a later netmapper will not improve it.
  That is the deal, it is in the file's own comments, and the dump marks every
  line that came from the file so it is visible rather than forgotten.
