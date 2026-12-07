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

## The bundle

One file, no install, for a host you cannot pip into.

```bash
python3 tools/make-bundle.py
```

Writes `dist/netmapper-<version>.pyz`. Copy it over and run it:

```bash
python3 netmapper.pyz plan gx-11-s72-p1
```

For a host you can only reach by mail - a `.pyz` is a zip, and a zip is what a
gateway strips:

```bash
python3 tools/make-bundle.py --mail
```

Writes `dist/netmapper-bundle-<version>.py`: the same bundle as plain ASCII
with a SHA-256 inside it. On the far side:

```bash
python3 netmapper-bundle-<version>.py
```

That checks the checksum, writes `netmapper.pyz` next to itself and tells you
the next command. A directory argument puts it somewhere else
(`python3 netmapper-bundle-<version>.py /srv/net`); `--list` shows what is
inside and writes nothing; a file a mail client reflowed is refused rather than
half-installed. Re-running it is safe - same contents, it says so; different
contents, it replaces and says so.

If you want the source on the far side, a zipapp is a zip:
`unzip netmapper.pyz -d netmapper-src`.

**What the bundle carries:** netmapper and fabric-weft - parsers and session
layer both. **Not** netmiko and paramiko, which are compiled and have to match
the host's Python; the jump host supplies those. So `show`, `drift` and the
renderers work from the bundle alone, and `plan` and `find` need the SSH stack
present - if it is missing, the first dial says so and names what to install.

It needs Python 3.11 or newer and says so plainly on an older one. Both forms
are built from the contents and nothing else - no build time, no host name - so
two people building from one commit get the same bytes, and "is this the one we
tested?" is a question `cmp` can answer.

**Old ERS/BOSS gear** needs SHA-1 key exchange and `ssh-rsa` host keys, which
paramiko 4 removed. The session layer still offers them where the library has
them; where it does not, a negotiation failure says so and names the fix
(`paramiko>=3.4,<4` on that host).
