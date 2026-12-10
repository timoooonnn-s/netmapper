# NetMapper - architecture

*A network plan of an Extreme Fabric Engine network, drawn from the network itself.*

**Status:** rebuilt and complete for Fabric Engine. Discovery, the four layers,
all four renderers, `find`, `drift`, `--anonymize`, the jump-host bundle and
live sessions are written and tested. netmapper still writes no SSH of its own:
sessions come from `fabric_weft.session`, the estate's shared read-only session
layer (0024), and everything else runs against replayed captures with no SSH
stack installed at all. Every choice below has a record in
[docs/decisions/](docs/decisions/); the numbers in brackets point at it. Read
[0001](docs/decisions/0001-rebuild.md) for why the first one went, and
[QUESTIONS.md](QUESTIONS.md) for what is waiting on an answer.

This document is the shape of the thing and the reasons for it. What it *does* -
every command, flag, config key, output file and finding - is
[docs/REFERENCE.md](docs/REFERENCE.md); how to work on it is
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).

---

## 1. What it is for

**Seeing how the network devices are connected** - and having that picture be
current, because it was generated from the devices this morning rather than
drawn by hand two years ago. (0013)

You give it one switch. It logs in read-only, learns the whole fabric from that
one session, expands outward over LLDP, and writes a plan: one interactive HTML
file and one editable `.drawio` file, per site.

It takes **nothing but credentials and a seed** - no DCIM, no IPAM, no
inventory export. A plan you cannot produce without someone else's export is a
plan you cannot produce on the day you need one. (0014)

Two things keep it worth running between audits:

- **drift** - what changed since the last plan;
- **find** - which switch and port an end device is on. (0008)

## 2. Constraints

| | |
|---|---|
| Read-only | Only `show` commands, enforced in the runner. Forever. (0017) |
| Python | 3.11+ (the work server) |
| Dependencies | Only what is already proven in this estate. (0018) |
| Transport | SSH only. ICMP to tell down from unreadable. No SNMP. (0002) |
| Parsing | From fabric-weft. None here. (0004) |
| Sessions | From `fabric_weft.session`, with its read-only guard. None here. (0017, 0024) |
| Delivery | `pip install -e .`, or one self-extracting text file that rebuilds this repository on a jump host (0033) |
| Credentials | Env or `getpass`. Never on disk. Runs as a person, never scheduled. (0021) |
| Output | One file per artifact, carried to a Windows notebook by share or download. (0019) |
| Storage | One JSON snapshot per run. No database. |
| Scale | 150+ nodes, grouped per site. (0012) |

## 3. How discovery works

```
one seed
   │
   ├─ 1. read it ───────────────────────────────────────────────┐
   │     probe -> platform (reopen once if it is not VOSS)      │
   │     in an SPB fabric?                                      │
   │        yes -> show isis lsdb + spbm nick-name              │
   │               = EVERY fabric member, from this one login   │
   │                                                            │
   ├─ 2. read each fabric member directly (bounded pool) ───────┤
   │     identity, ports, LLDP, IS-IS adjacencies, vIST/SMLT,   │
   │     MLT, VRFs, routes per VRF                              │
   │     (no ARP, no FDB: `find` reads those live - 0022)       │
   │                                                            │
   ├─ 3. expand by LLDP to what is not in the fabric ───────────┤
   │     BOSS stackables, Juniper, anything that speaks LLDP    │
   │                                                            │
   └─ 4. mark what is left, without expanding into it ──────────┘
         chassis MAC, LLDP name, ARP address, vendor from the
         MAC prefix (offline), and which port saw it
```

Stage 1 is the point: in a Fabric Connect network **one login to one switch
gives the whole fabric inventory** before any crawling starts. (0006)

Every edge carries the source that produced it, so the plan never draws a hint
as a fact: `isis` and `lldp` are authoritative, `vist` and `mlt` are structural,
`fdb`, `route` and `arp` are hints. Nothing is on the picture without a reason
attached, and anything the tool could not resolve is marked as such. (0005)

## 4. The plan: one topology, four layers

Drawn once, grouped per site and SPB area. One layer at a time, and **the
geometry never moves when you switch layers**, so the picture you learned stays
the picture you are reading. (0015)

| Layer | On the node | On the link |
|---|---|---|
| **Physical** (default) | name, model | port each end, speed, MLT/SMLT |
| **Fabric** | nickname, area, BEB/BCB | I-SIDs, vIST pairing, adjacency |
| **Routing** | VRFs present | VRF carried, next hops |
| **Inventory** | model, release, serial, uptime | - |

The default layer is the sparsest one on purpose. Everything else is a click,
and nothing is drawn that no layer asked for.

End devices are on no layer. There are thousands of them and they are not what a
network plan is for. They are what `find` answers. (0007, 0013)

## 5. Output

Produced on the jump host, carried to a Windows notebook by share or download -
so **every output is one file that is complete on its own**. Nothing is two
files that need each other, because one of them will arrive without the other.
(0019)

| File | For |
|---|---|
| `plan-<site>-<stamp>.html` | reading it: the four layers, search, zoom and pan, click for detail. Self-contained, no CDN, no fetches |
| `plan-<site>-<stamp>.drawio` | **changing it**: plain XML, free offline editor, stable ids so two plans diff |
| `plan-<site>-<layer>-<stamp>.svg` | printing it, pasting it into a document, and the case where the notebook will not run local JavaScript. Zero script |
| `plans/<stamp>/run.json` | the snapshot. Stays on the jump host; `find` and drift read it |

The editable artifact is the `.drawio` file. Dragging a node in the HTML is
transient and saved nowhere - that is what keeps the HTML one file. Which means
the generated layout has to be good and **identical run to run**: tiered,
grouped per site and SPB area, ordered by name and nickname. Deterministic
layout is a requirement, not a nicety.

At estate size (0012) the layout answers to shape as well as to order: a tier
wider than six boxes wraps onto another row, and the groups are arranged into
whichever number of columns brings the page closest to a 4:3 canvas. The HTML
zooms and pans over the result, because 170 devices scaled to fit a window is
a shape rather than a plan, and the findings panel folds by rule, because one
rule firing on thirty devices is one finding and thirty devices.

`--anonymize` strips host names, addresses and serials, because a plan on a
notebook is a plan that gets mailed on.

No Mermaid (unreadable past ~30 nodes), no GraphML, no DOT, no Visio, no Excel.

## 6. Platforms

| | |
|---|---|
| **Fabric Engine / VOSS** | Full. The flagship. Via fabric-weft. |
| **BOSS / ERS** | Read: identity, ports, MLTs, LLDP, the IST partner. Real work captures (0031). |
| **Juniper Junos** | Read: identity, ports, addresses, LLDP. Vendor documentation only, labelled as such (0031). No `show route`: a plain routing table on an SRX is tens of thousands of prefixes and the samples to write a parser from are not there. |
| anything else | A marked node: what was seen, by whom, vendor from its MAC. |

The three are registered in confidence order, which is also the order
`identify` tries them in. What a platform cannot know it leaves empty: an ERS
has no nickname, no I-SIDs and no VRFs, and a plan that draws those blank on an
ERS is right.

**A box is dialled as what it probably is, and read as what it turned out to
be** (0032). Each platform carries its own probe - `show sys-info` for Fabric
Engine and BOSS, `show version` for Junos - and the profile a session opens with
comes from what is already known for free: a platform already established, else
the system description a neighbour gave over LLDP, else Fabric Engine. Never
from a host name. The other families' probes are then asked in the session that
is already open, and only a family that wants a different netmiko profile costs
a second login - exactly one, counted against the same session budget as
everything else (0028).

**What is sent is a file; what parses it is not** (0035). Every command is a
`(label, command)` pair: the label binds one parser and is fixed, the text is a
default that `commands.toml` overrides per platform, per label and per software
release. `netmapper commands` prints the lot as that file. Identity is therefore
read first and alone - the release it answers with is what picks the commands
for everything after it - at no extra round trip, because identity was always
first and the probe has already run it. Every command, shipped or configured,
must start with `show` or `display`: the third lock on read-only (0002), on the
one door this opens.

So a vendor is two halves, deliberately: a parser in fabric-weft plus a platform
module here, which is code and needs captures - and its commands, which are
somebody else's knowledge and are a file.

EXOS, FortiGate and Check Point are not supported. (0011)

## 7. Drift and findings

Drift is against netmapper's own previous run (0014): devices and links that
appeared or vanished, software that changed, a port that moved, a VRF that
gained or lost a prefix.

Findings are annotations on the plan, not a separate report. The generic ones
are table stakes - unreachable, login failed, one-way LLDP, isolated segment,
single point of failure, duplicate address or host name. The ones worth having
are the fabric ones, because they are what actually breaks a Fabric Connect
network: vIST down, an SMLT single-homed right now, an MLT with a member down,
a nickname collision, a VLAN/I-SID binding two nodes disagree about, a service
with one attachment point, a VRF whose routes point where its peers' do not.

The snapshot carries an I-SID's bindings - its VLAN, its ports, its MLTs - per
device (0025), which is what the VLAN/I-SID rule reads. "An adjacency up with
no I-SID on the link" is not in that list and will not be: on SPB an I-SID is
bound at the edge and rides the whole fabric, so no link carries a particular
service. A service attached on exactly one node is what that concern looks like
in data that exists.

The VRF rule is written and reads the per-VRF summary the snapshot already has -
a count, a default-route flag, the next hops (0026). It says a VRF only one node
carries, a VRF with routes and no next hop, a default route some peers have and
others do not, and a peer whose table is empty or an order of magnitude short.
The GRT is left out of the comparisons - a core with a full table and an edge
with a default route is a network, not a fault.

Naming the prefix a peer is missing needs the prefixes themselves, which is an
order of magnitude more data than the whole rest of the plan. So it is a flag
and not the default (0027): `--with-routes` keeps every prefix, runs no extra
command, and turns a 1.2 MB snapshot into a 16 MB one at a thousand prefixes a
VRF. With it, the rule names the prefixes a peer is missing and the ones it
cannot forward, and `drift` names the prefixes a VRF gained and lost. The
reference has the measured table; the artifacts somebody reads are unchanged
either way, because the routes live in `run.json` alone.

## 8. Layout

```
netmapper/
├── pyproject.toml
├── netmapper.toml.example
├── commands.toml.example
├── src/netmapper/
│   ├── cli.py                  # plan / find / drift / runs / show / commands
│   ├── config.py               # netmapper.toml, and credentials that never touch it
│   ├── commands.py             # commands.toml: what is sent, per platform and release (0035)
│   ├── names.py                # host name patterns: what a name says, who may be dialled (0034)
│   ├── dial.py                 # the adapter onto fabric_weft.session; ICMP here (0024)
│   ├── model.py                # devices, links, evidence, findings
│   ├── collect.py              # the four stages of section 3: the run loop and sessions
│   ├── scope.py                # every limit a run has, and what it says when one bites (0040)
│   ├── claims.py               # what a neighbour said about a device, and what it means (0040)
│   ├── platforms/              # base.py, fabric_engine.py, boss.py, junos.py
│   ├── graph.py                # components, articulation points, bridges
│   ├── site.py                 # grouping by name prefix and SPB area
│   ├── layout.py               # tiered placement, deterministic, wrapped and fanned at scale
│   ├── layers.py               # the four projections of section 4
│   ├── locate.py               # find
│   ├── drift.py
│   ├── rules.py
│   ├── store.py
│   ├── oui.py                  # offline vendor lookup
│   ├── anonymize.py
│   └── render/                 # html.py, drawio.py, svg.py, term.py
├── netmapper                   # the launcher: run an unpacked copy, no install
├── tools/make-bundle.py        # the one self-extracting file that rebuilds this tree
├── docs/decisions/
└── tests/                      # replayed captures, a plan built by hand, and a 168-node estate
```

The layout holds no manual positions: the HTML is one file and saves nothing
(0019), so the generated geometry is the only geometry there is.

## 9. Out of scope

No web server, no database, no async framework, no daemon, no config push of any
kind, no JavaScript build step, no Docker, and no call that leaves the host -
including vendor lookups.