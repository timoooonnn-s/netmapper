# Reference

Every command, every flag, every config key, every file netmapper writes and
every finding it can make. [README](../README.md) is the short version;
[DESIGN](../DESIGN.md) is why it is shaped this way.

Common to every command: `--config FILE` (a `netmapper.toml` to read),
`--out DIR` (where runs are kept), `--user NAME` (who to log in as),
`--version`.

---

## `netmapper plan [SEED]`

Reads the network and writes a plan. The seed is one switch - a name or an
address; without one, `seed` from `netmapper.toml` is used.

It logs in to the seed, reads the fabric's own database so that **every member
of the SPB fabric is named from that one session**, then dials those members,
then follows LLDP outward to anything a neighbour called a bridge or a router.
A device it never managed to read is still on the plan, with the reason.

### Scope: how far it goes

| flag | what it does |
|---|---|
| `--depth N` | nothing more than N hops from the seed is dialled, fabric included |
| `--expand-hops N` | how far past the seed the LLDP crawl may wander. Default **2**. The fabric is exempt: one login names every member, so reading all of them is bounded whatever the diameter |
| `--no-expand` | the fabric only, follow no LLDP at all |
| `--area AREA` | only read this SPB area (repeatable) |
| `--site SITE` | only read this site, as `netmapper.toml` resolves site names (repeatable) |
| `--fabric-engine-only` | dial Fabric Engine switches and nothing else. A device whose LLDP description names another platform is never dialled; one that turns out to be another platform is left after the banner, before any other command runs |
| `--workers N` | sessions at a time. Default 4 |
| `--pace SECONDS` | wait this long before each session opens |

A scope limit is **a flag, not a cap**: what it left out is on the plan as an
`out-of-scope` finding naming the devices and the reason.

**A run cannot loop.** Every device is interned once, by system id, address,
name and MAC; only a device that has not been read is ever dialled. A cycle in
the network is a cycle in the drawing, not in the crawl.

**It says what it will do first.** Before the first session, `plan` prints its
bounds to stderr - the session cap, the workers, the pacing, the hop limits, the
mode - then one line per wave while it runs, then what it read:

```
reading gx-11-s72-p1 ...
bounds: at most 200 sessions, 4 at a time, LLDP expansion stops 2 hop(s) out
  wave 1: 1 to read, 1 session(s) used
  wave 2: 14 to read, 15 session(s) used
  read 168 of 171 devices in 171 session(s)
```

### Output

| flag | what it does |
|---|---|
| `--out-dir DIR` | write the artifacts here instead of into the run store |
| `--title TEXT` | heading for the plan |
| `--svg` | also write one SVG per layer |
| `--per-site` | also write one set of files per site, as well as the whole plan |
| `--anonymize` | pseudonyms instead of names, addresses, serials and service names |
| `--with-routes` | keep every VRF's prefixes in the snapshot. **A much larger file** - see below |

`plan` exits **1** when something critical is on the plan, **2** when it could
not start. That is what to key a scheduled check off - though netmapper runs as
a person, never as a service account.

### The files it writes

| File | For |
|---|---|
| `plan-all-<stamp>.html` | reading it: four layers, search, zoom and pan, click a node for detail. One file, no CDN, no fetches |
| `plan-all-<stamp>.drawio` | **changing it**: plain XML, free offline editor, stable ids so two plans diff |
| `plan-all-<layer>-<stamp>.svg` (`--svg`) | printing and pasting into a document. Zero script |
| `run.json` | the snapshot. Stays in the run store; `find`, `drift` and `show` read it |

### `--anonymize`

Host names, addresses, serials, MAC vendors' tails, site names, VRF names and
service names are replaced by stable pseudonyms; an address keeps its subnet
and a prefix keeps its length, so the plan still reads like a network. Before
anything is written, the whole document is swept for every value that was
replaced, and **the CLI writes nothing at all if one of them survived**. Nothing
about the jump host - no user name, no host name, no path - is in any artifact,
with or without the flag.

### `--with-routes`: the verbose snapshot

By default a snapshot keeps a *summary* of each routing instance: how many
prefixes, whether one is a default route, and the next hops, deduplicated.
That is what the findings and the routing layer read, and it is why the
snapshot of a 168-node estate is about **1.2 MB** - 0.66 MB of data and the
rest the indenting that lets you read it.

`--with-routes` keeps every prefix instead, with the next hops the switch
printed for it. It runs **no extra commands** and costs no extra time: the
whole table is already read on every node, used for the summary, and thrown
away. What it costs is space:

| prefixes per VRF | snapshot |
|---|---|
| summary only (the default) | 1.2 MB |
| 200 | ~4 MB |
| 1 000 | ~16 MB |
| 5 000 | ~76 MB |

One kept route is 43 to 55 bytes of JSON, and a run holds one per prefix per
VRF per device: at a thousand prefixes a VRF that is 336 000 of them. A full
internet table in the GRT is not in that table, because netmapper is not the
tool to hold one; if that is your GRT, use `--with-routes` with `--area` or
`--site`.

- The verbose snapshot is written **compact**, on one line. Indenting it is
  roughly three times the bytes and nobody reads a 45 MB file by eye. The
  default snapshot is still indented.
- **The HTML, drawio and SVG do not change in size.** They show the summary.
  `--with-routes` grows `run.json` alone, so the plan you hand somebody is the
  same plan either way.
- What it buys: findings that name the prefixes rather than counting them, and
  a `drift` that names the prefixes a VRF gained and lost - including the
  change a count cannot see, where one arrived as another left. `show` marks
  the instances whose routes were kept.

---

## `netmapper find REFERENCE`

Where is this thing, right now. Takes a MAC in any notation, an IPv4 address,
or a host name.

| flag | what it does |
|---|---|
| `--run WHICH` | which stored run to take the device list from. Default `latest` |
| `--start DEVICE` | ask this switch first |
| `--no-dns` | do not resolve host names |

A name goes through the system resolver - the same one that turns a switch name
into a session - and the answer says so: `pc-4711 resolved to 10.9.9.9 (DNS)`.
A name DNS does not know gets `DNS has no IPv4 address for <name>`, and
`--no-dns` says that it was not tried. IPv4 only: the answer is looked up in
ARP and FDB tables, which hold v4 and MACs.

`find` asks the switches **live** and stores nothing about what it finds. ARP
and MAC tables age out in minutes; a stored one answers confidently and wrongly.
It prefers routers first for an address and edge switches first for a MAC, and
stops at the first switch that learned the address on an access port rather than
from a neighbour. Its session budget is 10, not a sweep's 200.

Exits 0 when it found something, 1 when it did not.

---

## `netmapper drift`

What changed between two stored runs - against netmapper's own previous run, not
against an external source of truth.

| flag | what it does |
|---|---|
| `--run WHICH` | the newer run. Default `latest` |
| `--against WHICH` | the older run. Default: the one before the newer one |

It reports devices and links that appeared or vanished, a device that was
renamed (matched by system id, so a rename is a rename and not a death and a
birth), status changes, software and serial changes, a port that moved, I-SID
and service changes, and per VRF the prefixes gained and lost - by name when
both runs kept their routes, by count otherwise.

## `netmapper runs`

The stored runs, oldest first, out of the run store (`plans/` by default).

## `netmapper show [DEVICE]`

With no device: the whole plan as a summary, plus the findings worst-first. With
a device - a name, an address or a system id - everything the snapshot holds
about it: identity, ports, bundles, services, VRFs, links with the source of
each, and **why it is on the plan at all**, which is the evidence trail.

| flag | what it does |
|---|---|
| `--run WHICH` | which stored run to read. Default `latest` |

---

## `netmapper.toml`

Optional; everything has a working default. Read from `--config`, else
`./netmapper.toml`, else `~/.config/netmapper/netmapper.toml`. Copy
[netmapper.toml.example](../netmapper.toml.example) and edit.

| key | default | what it is |
|---|---|---|
| `seed` | - | the switch to start from when `plan` is given none |
| `plans` | `plans` | the run store |
| `workers` | 4 | sessions at a time |
| `pace` | 0.0 | seconds each session waits before opening |
| `max_sessions` | 200 | a guard against a runaway crawl. It counts sessions, not nodes |
| `expand_hops` | 2 | how far past the seed the LLDP crawl may wander. 0 is the same as `--no-expand` |
| `oui_file` | - | a local IEEE OUI file, if you have one. Nothing is ever fetched |
| `[[site]]` | - | `name` and `patterns`: what to call a site and which host names are in it |

Anything password-shaped in this file is a hard error, not a warning. There is
no key for credentials and never will be.

**Environment:** `NETMAPPER_USER`, `NETMAPPER_PASSWORD`. The password is read
once into memory, never written anywhere, and does not appear in any `repr`.

---

## The plan's four layers

The geometry never moves between them: the picture you learned is the picture
you are reading.

| Layer | On the node | On the link |
|---|---|---|
| Physical (default) | name, model | port each end, speed, MLT/SMLT |
| Fabric | nickname, area, BEB/BCB | I-SIDs, vIST pairing, adjacency |
| Routing | VRFs present | VRFs carried |
| Inventory | model, release, serial, uptime | - |

End devices are on no layer. There are thousands of them, and they are what
`find` answers.

---

## Every finding

Findings are annotations on the plan, not a report beside it. Each names the
devices it is about, the evidence, and what to do.

### Generic

| rule | severity | when |
|---|---|---|
| `unread-device` | warning | a device on the plan that could not be read, saying which way it failed: no answer, refused login, or read but not understood |
| `one-sided-lldp` | warning | one end sees a neighbour the other does not |
| `isolated-segment` | warning | a group of devices with no path to the rest |
| `single-point-of-failure` | warning | the one device whose loss splits the network |
| `single-link-of-failure` | warning | the one link whose loss splits the network |
| `duplicate-address` | critical | two devices answering to one address |
| `duplicate-name` | warning | two devices with one host name |

### Fabric

| rule | severity | when |
|---|---|---|
| `nickname-collision` | critical | two nodes claiming one SPBM nickname |
| `smlt-without-vist` | critical | an SMLT with no vIST partner |
| `bundle-member-down` | warning | an MLT or LACP bundle with a member down |
| `vlan-isid-disagreement` | critical | one VLAN bound to different I-SIDs on different nodes |
| `isid-vlan-disagreement` | critical | one I-SID bound to different VLANs |
| `service-attached-on-one-node` | info | a service several nodes carry with something plugged in at only one |

### Routing

| rule | severity | when |
|---|---|---|
| `vrf-has-no-next-hop` | warning | a VRF with prefixes and nothing to forward them to |
| `vrf-on-one-node` | info | a VRF no other node read carries |
| `vrf-default-route-disagreement` | warning | a default route some peers of a VRF have and others do not |
| `vrf-empty-on-some-peers` | warning | a VRF that has learned nothing on some of its members |
| `vrf-prefix-counts-disagree` | warning | peers of one VRF an order of magnitude apart. Stands down when the routes themselves are there |
| `vrf-prefixes-missing-on-peers` | warning | `--with-routes` only: the prefixes a peer is missing, by name, grouped by who is missing them |
| `vrf-prefix-unresolved` | warning | `--with-routes` only: a prefix a node holds and cannot forward while its peers can |

### Scope

| rule | severity | when |
|---|---|---|
| `out-of-scope` | info | devices a limit kept netmapper out of, and which limit |

---

## Platforms

Three families are read, and they are **not** equally well evidenced. The
difference matters when you act on a plan, so it is written here rather than
left to be inferred (decision 0031).

| Platform | Evidence behind it | How far to trust a finding |
|---|---|---|
| Fabric Engine / VOSS | real production and lab captures: twenty-five fixture folders, a four-node lab with adjacencies, SMLT, I-SIDs and a VRF | **Yes.** This is the family the tool is for |
| BOSS / ERS | real work captures of five commands on production switches, by way of switch-migrator | **Yes, for what it reads.** What is on the plan came off a switch; the gaps are listed below |
| Junos | vendor documentation only. No Junos box in this estate has been read through this code | **Read it, do not act on it.** The mapping is tested; whether it matches your SRXes is unknown |

They recognise themselves in words that do not overlap: `voss` / `vsp` /
`fabric engine`, `ethernet routing switch`, `junos` / `juniper`. The long
phrase for ERS is deliberate - `ers` matches the middle of `VERSION`, and a
Juniper EX calls itself an `Ethernet Switch` in its own LLDP description.

**What a platform cannot know, it leaves empty.** An ERS has no SPB system id,
nickname, area, I-SID, service, VRF or serial number, and a plan that draws
those blank on an ERS is correct rather than incomplete. The same is true of
`bundles` on a Junos node: a bundle on the plan is an MLT *number*, a Junos
aggregate is a *name*, and inventing ids to fill a column is worse than an
empty column.

### BOSS / ERS

Five commands: `show sys-info`, `show interfaces`, `show mlt`,
`show lldp neighbor`, `show ist`. You get the name, model, release and uptime;
every front port with its admin and operational state, speed and MLT; every MLT
with its name and members; the LLDP neighbours; and the SMLT partner, recorded
the same way a vIST pairing is, because it is the same relationship over a
different transport.

Three commands are deliberately **not** run:

- **`show running-config`** is the only place BOSS prints the operator's port
  names - and it prints RADIUS keys and SNMP communities in the clear. These
  artifacts get mailed. Port descriptions stay empty; the keys stay on the
  switch.
- **`show mac-address-table`** is the volatile table `find` reads live.
- **`show vlan`** has nothing on the plan to attach to: the service layer is
  I-SIDs.

An ERS bundle's SMLT flag and LACP state read as **unknown, not no**: the
commands that would say have no capture behind them anywhere.

### Junos

Three commands: `show version`, `show interfaces terse`, `show lldp neighbors`.
You get the host name, model and release; the front ports and their state;
every IP address the box holds, which is what lets another node's next hop
resolve to it; and the LLDP neighbours.

- Only real sockets become ports - `ge-0/0/0`, a channel like `t1-0/1/0:0`, a
  management `fxp0` or `em0`. The kernel's `dsc`, `gre`, `irb`, `lsi`, `vtep`,
  `lo0`, `st0` and the per-unit rows are configuration on a port, or no port.
- Loopback, unspecified and non-IP addresses are refused, as are the reserved
  `lo0.16384` / `lo0.16385` units: Junos's own internal addresses there include
  `10.0.0.1`, which is a plausible address of something else in a real network.
- A neighbour Junos reports on `xe-3/0/4.0` is recorded on `xe-3/0/4`.
- The role comes from the model string: `srx*` and `mx*` are routers, `ex*` is
  an access switch, **anything else is unknown** - there is sample output for
  those three and a role guessed from a product letter is a guess on the plan.
- **`show route` is not run.** A plain routing table on an SRX carrying a BGP
  feed is tens of thousands of prefixes, and the documented samples are almost
  all MPLS and single-prefix variants - a routing parser written from that would
  be the least trustworthy code in the tool sitting on the largest output. A
  Junos node contributes nothing to the routing layer; its links still come from
  both ends' LLDP.

### How a box is dialled, and how it is recognised (0032)

A netmiko profile is not decoration: it carries the driver, the prompt pattern,
the paging command and whether there is an `enable` step at all. VOSS's are not
an ERS's, and certainly not Junos's. So the profile is chosen before the login,
from what is already known **for free**:

| | |
|---|---|
| a platform already established on that device | use it |
| else the system description a neighbour gave over LLDP | the platform that recognises itself in it |
| else | Fabric Engine - what this estate is made of |

An address or a host name is never used. A naming convention is somebody's
habit, and acting on it would be a guess dressed as evidence.

Then the box is asked to introduce itself. **Each platform carries its own
probe** - `show sys-info` for Fabric Engine and BOSS, `show version` for Junos -
and the probes of the other families are asked **in the session that is already
open**, because a command on an open session is cheap and a login is not. Any
platform may recognise itself in any probe's answer: an ERS names itself in
Fabric Engine's probe, which is one round trip saved.

If the platform that answered wants a different profile than the session was
opened with, that session is closed and **exactly one** more is opened with the
right profile. Never a third. The reopen prints a line
(`gx-11-02: reopening as junos`) and is counted against `--max-sessions` like
any other session - a run with no budget left recognises the box, leaves it
`SEEN`, and says the limit is why.

So the cost of a box nobody described in advance is up to two extra commands,
plus one extra login if the first guess was the wrong family. A box LLDP already
described costs neither.

`--fabric-engine-only` is unaffected and still means what it says: that run
opens Fabric Engine sessions and no others, asks one probe, and declines
anything else before reading it.

---

## The bundle

One text file, no install, for a host you cannot pip into - the same shape as
TRuffle's and fabric-weft's bundles, because that is the delivery these hosts
already use (0033): one file, moved to the server, run there, and the whole
repository is on disk.

```bash
python3 tools/make-bundle.py
```

Writes `dist/netmapper-bundle-<version>.py`: plain ASCII, a base64 `tar.gz` of
the git-tracked tree with a SHA-256 inside it. No zip anywhere, because a zip is
what a mail gateway strips. On the far side:

```bash
python3 netmapper-bundle-<version>.py          # -> ./netmapper, or update in place
python3 netmapper-bundle-<version>.py /srv/net # unpack or update exactly there
python3 netmapper-bundle-<version>.py --list   # show the contents, write nothing
```

Run inside a folder that already holds netmapper - its git checkout included -
it updates that copy in place; anywhere else it creates `./netmapper`. Then:

```bash
cd netmapper && ./netmapper plan gx-11-s72-p1
```

`./netmapper` is the launcher: it puts `src/` on the path, finds fabric-weft,
and checks that this Python is 3.11 or newer before importing anything - so an
older interpreter gets one sentence and not a traceback. There is nothing to
install. `python3 -m netmapper` works too wherever `src/` is already on the
path.

**Updating.** A newer bundle rewrites what changed, says so file by file, and
removes files the new version dropped - but only files a bundle installed, which
is what `.netmapper-files` in the folder records. A file a mail client reflowed
is refused by the checksum rather than half-installed. Re-running the same
bundle reports every file unchanged and touches nothing. An older bundle over a
newer copy asks first.

**What it carries:** netmapper's own git-tracked tree, all 88 files of it -
source, launcher, tests, `docs/decisions/`, and `tools/make-bundle.py` itself,
so a far side that is a git checkout can build the next bundle (an unpacked copy
is not one, and says so). 283 KB of text.

**What it does not carry.**

| | |
|---|---|
| **fabric-weft** | a separate repository with a bundle of its own. Unpack `fabric-engine-parser-bundle-<version>.py` next to netmapper's folder, so `../fabric-engine-parser/src/fabric_weft` exists - or install it. netmapper parses nothing and opens no session without it (0004, 0024) |
| **netmiko, paramiko** | compiled, and they have to match the host's Python and OpenSSL. The jump host's own. Without them `show`, `drift` and re-rendering still work; `plan` and `find` say what to install |
| **your files** | `netmapper.toml`, `plans/`, `runs/`, `.git`, `.venv` are never packed, never overwritten and never removed |

The unpacker looks for fabric-weft and prints which case the host is in, with
the path it expects, so nothing has to be discovered later.

It is built from the contents and nothing else - no build time, no host name, no
owners - so two people building from one commit get the same bytes, and "is this
the one we tested?" is a question `cmp` can answer. Two different builds may not
share a file name: bump `__version__` in `src/netmapper/__init__.py` (and
`pyproject.toml`, which must agree) or pass `--force`. Building needs git;
unpacking needs Python 3.8 and the standard library, and netmapper itself 3.11.

**Old ERS/BOSS gear** needs SHA-1 key exchange and `ssh-rsa` host keys, which
paramiko 4 removed. The session layer still offers them where the library has
them; where it does not, a negotiation failure says so and names the fix
(`paramiko>=3.4,<4` on that host).
