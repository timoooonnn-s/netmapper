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

## Credentials

Your own, every run. From `NETMAPPER_USER` / `NETMAPPER_PASSWORD`, or asked for
at the prompt. Never from a file: netmapper refuses to start if it finds
anything password-shaped in `netmapper.toml`.

## The five commands

```bash
netmapper plan gx-11-s72-p1       # read the network, write a plan
netmapper find 00:1b:4f:12:34:56  # which switch and port is this on
netmapper drift                   # what changed since the last plan
netmapper runs                    # the stored runs
netmapper show gx-11-s72-p1       # one device, and why it is on the plan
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

## The flags worth knowing

| | |
|---|---|
| `--depth N` | read nothing more than N hops from the seed |
| `--expand-hops N` | how far past the seed the LLDP crawl may wander (default 2 - the fabric is never cut by this) |
| `--fabric-engine-only` | dial Fabric Engine switches and nothing else |
| `--no-expand` | the fabric only, follow no LLDP |
| `--anonymize` | pseudonyms instead of names, addresses and serials |
| `--with-routes` | keep every prefix in the snapshot - **a much larger file** |
| `--svg`, `--per-site` | more output formats, more files |

A run prints its own bounds before it opens a session - the session cap, the
workers, the hop limits - and a line per wave while it works, so a long sweep
is never silent. Every flag, every config key and every output file is in
[REFERENCE](docs/REFERENCE.md).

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
