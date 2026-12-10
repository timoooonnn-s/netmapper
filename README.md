# netmapper

A network plan of an Extreme Fabric Engine network, **drawn from the network
itself** - this morning, not two years ago by hand.

You give it one switch. It logs in read-only, learns the whole fabric from that
one session, expands outward over LLDP, and writes a plan you can read, edit,
print and mail.

It takes nothing but a seed and your credentials. No DCIM, no IPAM, no
inventory export: a plan you cannot produce without someone else's export is a
plan you cannot produce on the day you need one.

**Read-only. Only `show` commands, forever.** The guard is in the session
layer, not here - netmapper has no code that could send anything else.

---

## Install

From a checkout, with its sibling library beside it -
[fabric-weft](../fabric-engine-parser), which carries both the parsers and the
session layer:

```bash
pip install -e ../fabric-engine-parser && pip install -e .
```

A live run also needs the SSH stack, which belongs to the session layer:

```bash
pip install -e '../fabric-engine-parser[session]'
```

Without it, everything that needs no device still works - reading a stored run,
drift, re-rendering - and `plan` says in one sentence what to install.

**Onto a jump host that cannot install anything**, one text file copied or
mailed over:

```bash
python3 tools/make-bundle.py
```

That writes `dist/netmapper-bundle-<version>.py` - plain ASCII, a checksum
inside, no zip for a gateway to strip. Move it to the host and run it there:

```bash
python3 netmapper-bundle-<version>.py
```

It rebuilds this repository into `./netmapper` and tells you the next command.
Nothing to install: `./netmapper plan <switch>` puts `src/` on the path itself.
Run a newer bundle in the same folder to update it. Same shape as TRuffle's and
fabric-weft's bundles (0033).

fabric-weft is **not** in that bundle - it is a separate repository with a
bundle of its own. Unpack it next to netmapper's folder, or install it;
netmapper's unpacker says which of the two the host is in.
[REFERENCE](docs/REFERENCE.md#the-bundle) has it in full.

## Telling it about your estate

`netmapper.toml` is optional and everything in it has a working default, but two
sections are worth the five minutes, because they are what this tool cannot
discover - your naming standard:

```toml
[roles]                                   # what a name says a box probably is
switch = ["??-??-s00-??*"]                #   ? any char   x any letter
router = ["??-??-j00-??*", "??-??-c00-??*"]  #   0 any digit  * the domain
firewall = ["fw-???-???*"]
loadbalancer = ["adc-???-???*"]

[dial]                                    # who this tool may log in to
only = ["??-??-s00-??*"]                  #   nothing but switches, to start
never = ["fw-???-???*", "adc-???-???*"]   #   whatever else says otherwise
```

`[roles]` is what makes the hundred devices around the fabric that nobody logs
in to readable - each drawn as what its name says it probably is, marked with a
`?`, because a naming convention is a convention and not evidence. `[dial]` is
the hard limit: `never` beats everything, it binds the fabric too, and a device
it keeps netmapper out of is still on the plan with that line of config named as
the reason. Both are in
[REFERENCE](docs/REFERENCE.md#host-name-patterns), with the full pattern
dialect and the one sharp edge in it.

## Changing what it sends

Every command netmapper runs is in a catalogue, and `commands.toml` is where you
override one - per platform, per command, **per software release**:

```bash
netmapper commands > commands.toml   # every command it would send, as a file
```

Keep the lines you want to own, delete the rest. A release block only applies to
the boxes that reported a matching release:

```toml
[fabric_engine.release."8.*"]
lacp = "show lacp interface all"

[junos]
probe = "show version brief"
```

This is for the half of this tool that is somebody else's knowledge: which
release prints which table, and what a Junos or a Cisco box really answers to -
ours for Junos are read off documentation and have never run against a real box.
Ask the person who knows, edit the file, no release of netmapper needed.

**It is still read-only.** Every command in that file must start with `show` or
`display`, and so must every command that ships; the check runs over both.
Labels - the `lacp` on the left - are **not** editable: each one feeds a
particular parser, so a label netmapper does not know is an error rather than a
round trip nobody reads.
[REFERENCE](docs/REFERENCE.md#commandstoml) has all of it, 0035 the reasoning.

## Credentials

Your own, every run. From `NETMAPPER_USER` / `NETMAPPER_PASSWORD`, or asked for
at the prompt. Never from a file: netmapper refuses to start if it finds
anything password-shaped in `netmapper.toml`.

## Start here, on a real network

```bash
netmapper plan gx-11-s72-p1 --dry-run
```

One login. It reads the seed, then prints every device a real run would log in
to next and why, and stops - no files, nothing else touched. Narrow it, run it
again, and when the list is the one you meant, drop `--dry-run`.

```bash
netmapper plan gx-11-s72-p1 --scope seed      # one session: where am I?
netmapper plan gx-11-s72-p1 --scope site      # the fabric, this site only
netmapper plan gx-11-s72-p1 --confirm --for 10m
```

`--scope seed` is the cheapest useful run there is: one login names every member
of the fabric from the IS-IS database and draws every neighbour the seed can
see. `--confirm` asks before each wave of logins (`y`, `a` for all the rest,
`n` to stop). `--for 10m` stops opening sessions after ten minutes and writes
what it has.

## The seven commands

```bash
netmapper plan gx-11-s72-p1       # read the network, write a plan
netmapper find 00:1b:4f:12:34:56  # which switch and port is this on
netmapper drift                   # what changed since the last plan
netmapper runs                    # the stored runs
netmapper show gx-11-s72-p1       # one device, and why it is on the plan
netmapper anonymize               # a shareable copy of a run already taken
netmapper commands                # every command it would send, as a file
```

- **`plan`** logs in to the seed, learns every fabric member from that one
  session, follows LLDP two hops further, and writes the plan plus a snapshot.
  Exits 1 when something critical is on the plan, 2 when it could not start.
- **`find`** takes a MAC, an IP or a host name - names go through DNS - and
  asks the switches where it is, live. Nothing about end devices is ever stored.
- **`drift`** compares two stored runs: devices and links that came and went,
  software that changed, a port that moved, a VRF that gained prefixes.
- **`runs`** lists what is in the run store; **`show`** prints one device out of
  a stored run, with the evidence for every line of it.
- **`anonymize`** makes a pseudonymous copy of a stored run - same shape, same
  relations, no names, addresses, serials or sites - as a run of its own. The
  original stays. The mapping back is written nowhere.
- **`commands`** prints every command netmapper would send to every platform, as
  a `commands.toml` you can edit and keep. See below.

## The flags worth knowing

| | |
|---|---|
| `--dry-run` | read the seed, print what a real run would dial, stop. One session |
| `--scope WORD` | `seed`, `fabric`, `site` or `estate` - a coherent set of limits in one word |
| `--confirm` | ask before each wave: `y`, `a` for all the rest, `n` to stop |
| `--for TIME` | open no new sessions after `90s`, `5m`, `1h` |
| `--depth N` | read nothing more than N hops from the seed, **fabric included**. `0` reads the seed alone |
| `--expand-hops N` | how far past the seed the LLDP crawl may wander (default 2) |
| `--no-fabric` | take the fabric's roster without logging in to its members |
| `--with-endpoints` | draw phones and printers as devices instead of counting them per port |
| `--never-dial PAT` | never log in to a host name like this - the one limit that binds the fabric too |
| `--dial-only PAT` | log in to nothing else |
| `--through PAT` | one direction only: read what lies past a device whose name matches |
| `--fabric-engine-only` | dial Fabric Engine switches and nothing else |
| `--no-expand` | the fabric only, follow no LLDP |
| `--anonymize` | pseudonyms instead of names, addresses and serials |
| `--with-routes` | keep every prefix in the snapshot - **a much larger file** |
| `--svg`, `--per-site` | more output formats, more files |

`--depth` and `--expand-hops` are not independent: the LLDP crawl stops at
whichever is tighter, so `--depth 3` with the default `--expand-hops 2` is the
same run as neither. The bounds line says which one is actually doing the work.

A run prints its own bounds before it opens a session - the session cap, the
workers, the hop limits, the time budget - then a line per device as it is read,
with how long it took. Ctrl-C, a declined wave and a spent budget all leave a
plan behind, marked incomplete. Every flag, every config key and every output
file is in [REFERENCE](docs/REFERENCE.md).

## What you get

One topology, four layers, and **the geometry never moves when you switch
layers** - so the picture you learned stays the picture you are reading.
Physical, Fabric, Routing, Inventory, in one HTML file with no CDN and no
fetches, one drawio file you can edit, optional SVGs, and a `run.json` snapshot
that `find` and `drift` read.

Every link carries the source that produced it, so the plan never draws a hint
as a fact. A device nobody could log into is still on the plan, marked, with the
reason beside it: a plan with holes in it beats no plan.

## Platforms

| Platform | What it reads | How far to trust it |
|---|---|---|
| Fabric Engine / VOSS | everything: fabric, services, routing, bundles | **the family the tool is for** |
| BOSS / ERS | identity, ports, MLTs, LLDP, the IST partner | **what it reads, it read off a switch** - from real production captures |
| Juniper Junos | identity, ports, addresses, LLDP | **read it, do not act on it** - mapped from vendor documentation, never yet run against a real box |
| anything else | a marked node: what was seen, by whom, and the vendor from its MAC (offline) | - |

Each of the three is dialled with its own netmiko profile and asked its own
probe, so a Junos or an ERS box is reached rather than only recognised through a
neighbour (0032); a box nobody described in advance may cost one extra login,
which counts against `--max-sessions` like any other. An ERS has no SPB
nickname, no I-SIDs and no VRFs, and a plan that shows those blank on an ERS is
correct, not incomplete. Nothing in here maps command output
that nobody has seen; where the evidence is documentation rather than a capture,
it says so - on the plan, in the module, and in the run's own warnings
(decisions 0010, 0031).

## The rest of the documentation

| | |
|---|---|
| [docs/REFERENCE.md](docs/REFERENCE.md) | every command, flag, config key, output file and finding, in detail |
| [DESIGN.md](DESIGN.md) | the shape of the whole thing in one page: why it is built this way |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | running the checks, the fixtures, adding a platform or a rule |
| [docs/decisions/](docs/decisions/) | one numbered record per decision, never rewritten |
| [QUESTIONS.md](QUESTIONS.md) | what is waiting on a decision that is not the code's to make |

Read DESIGN and the decisions before changing anything structural: most of what
looks arbitrary in here is load-bearing.
