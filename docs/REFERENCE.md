# Reference

Every command, every flag, every config key, every file netmapper writes and
every finding it can make. [README](../README.md) is the short version;
[DESIGN](../DESIGN.md) is why it is shaped this way.

Common to every command: `--config FILE` (a `netmapper.toml` to read),
`--commands FILE` (a [`commands.toml`](#commandstoml): what to send to each
platform), `--out DIR` (where runs are kept), `--user NAME` (who to log in as),
`--version`.

---

## `netmapper plan [SEED]`

Reads the network and writes a plan. The seed is one switch - a name or an
address; without one, `seed` from `netmapper.toml` is used.

It logs in to the seed, reads the fabric's own database so that **every member
of the SPB fabric is named from that one session**, then dials those members,
then follows LLDP outward to anything a neighbour called a bridge or a router.
A device it never managed to read is still on the plan, with the reason.

### Seeing what it will do first

| flag | what it does |
|---|---|
| `--continue [RUN]` | carry on from a stored run instead of starting over. No value means the latest. See [carrying on](#carrying-on-from-a-stopped-run) |
| `--dry-run` | log in to the seed, print every device a real run would dial next and why, and stop. One session, no files written |
| `--scope WORD` | one word for a set of limits: `seed`, `fabric`, `site` or `estate`. Every other flag still wins |
| `--confirm` | ask before each wave of logins: `y` this one, `a` all the rest, `n` stop and keep what was read, `l` list them |
| `--for TIME` | open no new sessions after `90s`, `5m`, `1h`. What was read is still written |
| `--label TEXT` | name this run, so it can be found later and kept: `--label "before the core swap"` |
| `--scheduled` | a scheduler started this run, not a person. Recorded on the run; it changes nothing about what the run does |

**`--dry-run` is the first run to do on a network you have not mapped.** The
list it prints comes from the same code that does the dialling, so it is not a
guess about what would happen - it is what would happen. Narrowing and trying
again costs one login:

```
a real run would log in to 148 device(s) next:

  144 because a fabric member
    gx-11-s72-p1                 10.11.72.1       access switch  fabric_engine  1 hop(s) out
    ...
  4 because LLDP calls it a bridge or a router
    fw-fra-001                   10.11.9.4        firewall       2 hop(s) out

and would leave out:
  3 device(s) were not read because netmapper.toml says never dial "fw-???-???*"

no files were written. Drop --dry-run to do it, or narrow it first:
  --scope seed|fabric|site   --depth N   --dial-only PATTERN   --for 5m
```

**The four scopes.**

| `--scope` | sessions | what you get |
|---|---|---|
| `seed` | **1** | the seed read; its whole fabric named, nicknamed and drawn from the IS-IS roster; every neighbour it can see drawn. Nothing else dialled |
| `fabric` | the fabric | every fabric member read properly. No LLDP crawl at all |
| `site` | bounded | the fabric and its neighbours, but only at the site the seed turns out to be at. Worked out *after* the seed is read, because a site comes from a name and a seed is usually an address |
| `estate` | up to the cap | as far as the hop limits allow. The default |

### Carrying on from a stopped run

A run of four hundred devices takes a while, and the normal way to work with
one is to watch it, stop it, look at the plan, and then want the rest.

```
netmapper plan 10.0.0.1          # ctrl-c twenty minutes in
netmapper plan --continue        # read the rest; what it read stays read
```

`--continue` takes the stored run as its starting state. Every device that was
read stays read and is **not dialled again**; the waves pick up from the ones
that were only ever seen. With nothing left to read it opens no session at all.

With no value it continues the latest run. Give a run id to continue a
different one.

**Widening is the other half of it.** The scope gates are applied to the
stored devices exactly as they are to new ones, so raising a limit reads what
the old one refused and nothing else:

```
netmapper plan 10.0.0.1 --depth 2     # finished, and said what it left out
netmapper plan --continue --depth 4   # go and get it
```

| | |
| --- | --- |
| what it re-reads | nothing. Not even the seed |
| where the fabric roster comes from | the stored plan: a device with an SPB system id that IS-IS named |
| where the hop counts come from | breadth-first over the stored links, which is the same answer a fresh run computes |
| where it is saved | a **new** run of its own. The run it came from is left alone, because `drift` needs it |
| continuing a run that finished | allowed, and free if there is nothing left to do |
| continuing with a different seed | refused: a plan is a walk out from one switch |

**It does not check whether the network changed.** The plan it continues from
is a snapshot of a moment, and the half it did not read is as old as that
snapshot. A continued run records `continued_from`, and one that carries on
from a plan more than six hours old puts a `carried-over` warning on the plan
saying how many devices came from when (0005, 0043). For a plan that is all of
one moment, run it fresh.

### Scope: how far it goes

| flag | what it does |
|---|---|
| `--depth N` | nothing more than N hops from the seed is dialled, **fabric included**. `--depth 0` is the tightest run there is: one login, and every fabric member and LLDP neighbour still named on the plan from it |
| `--expand-hops N` | how far past the seed the LLDP crawl may wander. Default **2**; **0** follows no LLDP at all. Fabric members are exempt from *this* limit - one login names every member, so reading the fabric is bounded whatever its diameter - but not from `--depth` |
| `--with-endpoints` | draw the phones, printers and servers LLDP mentions as devices of their own, instead of counting them on the port they were seen on |
| `--dial-only PATTERN` | log in to nothing but host names matching this (repeatable; adds to `[dial] only`) |
| `--never-dial PATTERN` | never log in to a host name matching this (repeatable; adds to `[dial] never`). Beats `--dial-only` |
| `--area AREA` | only read this SPB area (repeatable) |
| `--site SITE` | only read this site, as `netmapper.toml` resolves site names (repeatable) |
| `--workers N` | sessions at a time. Default 4 |
| `--pace SECONDS` | wait this long before each session opens |

A scope limit is **a flag, not a cap**: what it left out is on the plan as an
`out-of-scope` finding naming the devices and the reason.

**The two hop limits are not independent.** The LLDP crawl stops at whichever
of `--depth` and `--expand-hops` is tighter, so `--depth 3` with the default
`--expand-hops 2` is the same run as neither flag. The bounds line names the one
that is actually doing the work (0036).

**A roster is not a distance (0037).** The IS-IS database names every member of
the fabric from one login, and says nothing about how far away any of them is.
Members are therefore not filed as "one hop out": distance comes from a real
adjacency or an LLDP neighbour, or it stays unknown. With no `--depth`, a member
at unknown distance is read, which is the whole point of 0006. With a `--depth`,
"I do not know how far" is further than you asked for, so it is drawn from the
roster and not dialled. This is why `--depth 1` from a fabric switch reads its
neighbours and not two hundred switches.

**The name gates bind the fabric too.** `--never-dial` and `--dial-only` are
somebody saying which boxes are theirs to log in to, and that holds wherever a
box sits (0034). Patterns are the dialect in
[host name patterns](#host-name-patterns).

There was a third, `--through`, which gated on the chain of devices between a
box and the seed rather than on the box. Nobody could work out what it would
include without replaying the crawl in their head, which is the opposite of
what a scope flag is for. It is gone (0040).

**A run cannot loop.** Every device is interned once, by system id, address,
name and MAC; only a device that has not been read is ever dialled. A cycle in
the network is a cycle in the drawing, not in the crawl.

**It says what it will do first.** Before the first session, `plan` prints its
bounds to stderr - the session cap, the workers, the pacing, the hop limits, the
mode - then one line per wave while it runs, then what it read:

```
reading gx-11-s72-p1 ...
bounds: at most 200 sessions, 4 at a time, no new sessions after 10m, the LLDP crawl stops 2 hop(s) out, dials only ??-??-s00-??*; never fw-???-???*
  wave 1: 1 to read, 1 session(s) used
  [1/1] gx-11-s72-p1  read 3.2s
  wave 2: 14 to read, 15 session(s) used, about 1m 10s
  [ 1/15] gx-11-s00-b01  read 2.9s
  [ 2/15] gx-11-s00-b02  unreachable 0.4s
  read 168 of 171 devices in 171 session(s)
```

One line per device as it finishes, with its status and how long it took: a
long sweep that says nothing for six minutes looks exactly like a hang. The
timings are what the next wave's estimate is made of.

**A run that stops early still writes its plan.** A spent `--for` budget, a
declined wave and ctrl-C all end the same way: what was read is saved, and the
plan carries a `run-stopped` finding saying why and how much is missing. Nothing
is thrown away for having been interrupted - and `netmapper plan --continue`
reads the rest without dialling any of it again, see
[carrying on](#carrying-on-from-a-stopped-run).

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
| `plan-all-<stamp>.html` | reading it: four layers, search, zoom, pan, focus. One file, no CDN, no fetches |
| `plan-all-<stamp>.drawio` | **changing it**: plain XML, free offline editor, stable ids so two plans diff |
| `plan-all-<layer>-<stamp>.svg` (`--svg`) | printing and pasting into a document. Zero script |
| `run.json` | the snapshot. Stays in the run store; `find`, `drift` and `show` read it |

#### Reading a big plan in the HTML

| | |
|---|---|
| click a device | its detail in the side panel: identity, ports, links, and why it is on the plan |
| **double-click** a device | keep just it and what it is cabled to; everything else is hidden |
| shift + double-click | add another device to the focus |
| **double-click the background**, escape, or **unfocus** | show the whole plan again |
| the zoom box | type a percentage and press enter; empty or `fit` means the whole plan. 5% to 800% |
| ctrl/cmd + wheel, `+`, `-`, `0` | zoom; drag the background to move about |

A device whose SPB area nobody knows - anything LLDP named that was never
dialled - is drawn inside its own site's frame rather than in one of its own
(0041). Only a known area that disagrees splits a site into two frames.
| drag a device | move the box. Not saved anywhere, by design (0019) |

`fit` means the whole plan in the pane, both ways, centred with room around it.
Focus hides rather than dims, because at four hundred devices dimmed spaghetti
is still spaghetti (0038).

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
| `--against WHICH` | the older run. Default: the newest run that may be compared - see below |

### Which run it compares against

Not simply the run before, which is a trap as soon as anything but a person
makes runs. Two kinds of stored run are no use as a baseline, and both are
**skipped**, with the reason printed above the report:

| skipped | why |
|---|---|
| a run that did not finish | a diff against it reports every device it never reached as having vanished, and then as having come back next time |
| a run that asked a different question | a `--scope seed` look at one switch and a sweep of the estate are both correct plans; comparing them is not a comparison |

"The same question" means **the same seed and the same coverage**: the hop
limits, the session cap, the area and site filters, the dial patterns, whether
the fabric was read, whether endpoints were drawn and whether routes were kept.
Workers, pace and the time budget are not part of it - they change how long a
run takes, not what it is allowed to reach (0044).

Every run carries the limits it ran with, so this needs nothing of you.
`netmapper runs` shows them, and `--against RUN` compares any two plans you
name, skipping nothing: typing a run id is saying which two you mean.

If nothing is comparable, `drift` says so and names what it passed over, which
is a different message from "this is the only run there is".

It reports devices and links that appeared or vanished, a device that was
renamed (matched by system id, so a rename is a rename and not a death and a
birth), status changes, software and serial changes, a port that moved, I-SID
and service changes, and per VRF the prefixes gained and lost - by name when
both runs kept their routes, by count otherwise.

## `netmapper commands`

Prints every command netmapper would send - each platform's probe, every
labelled step, and any release block - as valid TOML, with each line marked if
it came from your file.

```bash
netmapper commands                 # what this run would send
netmapper commands > commands.toml # a file you can edit, then keep
```

It opens no session and reads no run. It is also how a bad `commands.toml` gets
caught: a typo is an error here, before anybody logs in to anything.

---

## `netmapper runs`

The stored runs, oldest first, out of the run store (`plans/` by default). Each
line carries what tells one run from another: its id, whether a scheduler made
it, the `--label` it was given, whether it finished, and what it carried on from.

## `netmapper show [DEVICE]`

With no device: the whole plan as a summary, plus the findings worst-first. With
a device - a name, an address or a system id - everything the snapshot holds
about it: identity, ports, bundles, services, VRFs, links with the source of
each, and **why it is on the plan at all**, which is the evidence trail.

| flag | what it does |
|---|---|
| `--run WHICH` | which stored run to read. Default `latest` |

## `netmapper anonymize`

A pseudonymous copy of a run that has already been taken, as a run of its own.
Same devices, same links, same shape; no host names, addresses, MACs, serials,
system ids, VRF names, service names or site labels. The original run stays
where it is.

| flag | what it does |
|---|---|
| `--run WHICH` | which stored run to copy. Default `latest` |
| `--title TEXT`, `--out-dir DIR`, `--svg`, `--per-site` | as for `plan` |

`plan --anonymize` pseudonymises as it renders, which has to be decided before
the sweep. This does it afterwards, which is when the question usually comes up
(0038). The mapping back to the real names is **not written anywhere**: a file
that turns the pseudonyms back into host names, kept next to the pseudonyms, is
the host names (0019). If anything recognisable survives the sweep, nothing is
written and the run says what leaked.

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
| `depth` | - | how far out a run may go, in hops, fabric included. `--depth` wins. `0` reads the seed only |
| `expand_hops` | 2 | how far past the seed the LLDP crawl may wander. **0** follows no LLDP at all |
| `scope` | - | `seed`, `fabric`, `site` or `estate`, as a default for `--scope` |
| `confirm` | false | ask before each wave of logins. Worth leaving on in a production estate |
| `max_time` | 0 | seconds a run may spend opening sessions. 0 is no limit |
| `with_endpoints` | false | draw phones and printers as devices instead of counting them per port |
| `oui_file` | - | a local IEEE OUI file, if you have one. Nothing is ever fetched |
| `commands` | - | a [`commands.toml`](#commandstoml) somewhere other than beside this file |
| `[[site]]` | - | `name` and `patterns`: what to call a site and which host names are in it |
| `[roles]` | - | `switch`, `router`, `firewall`, `loadbalancer`: which host names are which, for the devices nobody logs in to |
| `[dial]` | - | `only` and `never`: which host names this tool may log in to at all |

### Host name patterns

`[[site]]`, `[roles]`, `[dial]` and the three pattern flags all read the same
dialect - the one a naming standard is written in, **not** shell globs or a
regex:

| | |
|---|---|
| `?` | any one character |
| `x` | any letter |
| `0` | any digit |
| `*` | anything, usually the domain |
| `\x` | a literal `x` |

A pattern is matched against the whole name, against the short name, and - if it
contains no `-`, `.` or `_` - against each segment of the name:

```
??-??-s00-??*      gx-11-s72-p1   gx-11-s72-p1.fra.example.net
s00                any name with an s-and-two-digits segment
*-s72-*            any name with that segment, anywhere
*.fra.example.net  one domain
```

Anything that is not in the table is a literal, so a regex pasted in from
elsewhere matches nothing rather than half the estate. **`x` and `0` are never
literal**, which is the one sharp edge: `gx-11-*` also matches `ga-11-anything`,
and `g\x-11-*` is how you say you meant the letter. This is why `[[site]]`
patterns match slightly more than they did before 0034 - a site label on a
group, at worst.

#### `[roles]`: what a name says a box is

```toml
[roles]
switch = ["??-??-s00-??*"]
router = ["??-??-j00-??*", "??-??-c00-??*"]
firewall = ["fw-???-???*"]
loadbalancer = ["adc-???-???*"]
```

First match wins. A guess only ever fills a role that is still unknown - what a
device said about itself always wins - and it is drawn with a **`?`** after it
(`firewall?`) and recorded as `Source.NAME`, the weakest source there is. That
is what makes the ring of devices around the fabric readable instead of a row of
grey boxes, without the plan claiming a convention is a fact (0034).

#### `[dial]`: who may be logged in to

```toml
[dial]
only = ["??-??-s00-??*"]              # log in to nothing else
never = ["fw-???-???*", "adc-???-???*"]  # whatever else says otherwise
```

`never` beats `only`. Both bind the fabric as well as the crawl. Neither changes
what is **drawn**: a device netmapper may not dial is on the plan from what its
neighbours said, with the pattern that kept it out named in the findings. The
flags `--dial-only` and `--never-dial` add to these lists; nothing removes from
them.

Anything password-shaped in this file is a hard error, not a warning. There is
no key for credentials and never will be.

**Environment:** `NETMAPPER_USER`, `NETMAPPER_PASSWORD`. The password is read
once into memory, never written anywhere, and does not appear in any `repr`.

---

## `commands.toml`

Optional; every command has a working default. Read from `--commands`, else
`./commands.toml`, else `~/.config/netmapper/commands.toml`, else not at all.
Copy [commands.toml.example](../commands.toml.example), or start from
`netmapper commands > commands.toml`.

This is the one file where **what netmapper sends** is yours to change, and it
exists because the things that make a command wrong are things this repository
does not know: which release prints which table, what the Junos commands really
are (ours are read off documentation, 0031), and what the next vendor answers
to. Decision 0035 has the reasoning.

```toml
[fabric_engine.steps]
lldp = "show lldp neighbor summary"      # one label, one command

[fabric_engine.release."8.*"]
lacp = "show lacp interface all"         # only on 8.x boxes

[junos]
probe = "show version brief"             # the command that identifies a family
```

| | |
|---|---|
| `[<platform>]` | `fabric_engine`, `boss`, `junos`. `probe = "..."` sets the command that makes the family name itself |
| `[<platform>.steps]` | `label = command`, for every device of that platform |
| `[<platform>.release."<pattern>"]` | the same, for the releases the pattern matches. First matching block wins; it sits on top of `[<platform>.steps]` |

**The label is not yours to invent.** Each one feeds a particular fabric-weft
parser, so `lldp` means "the output `show lldp neighbor` produces". A label
netmapper does not parse is an error, not a new command: output nobody reads is
a round trip for nothing. `netmapper commands` lists every label there is.

**Every command must be a read.** It has to start with `show` or `display`, and
may not contain `;`, `&`, a backtick, `$(` or a newline. This is checked on the
shipped commands too. netmapper has no code that could send a configuration
command and the session layer refuses one as well (0002) - this is the third
lock, on the one door this file opens. What it cannot judge for you is secrecy:
`show running-config` is read-only and prints SNMP communities and RADIUS keys
in the clear, which is why no parser here asks for it.

**Release patterns** are the [host name dialect](#host-name-patterns), matched
against the release the box reported in its own identity command. That is why
identity is always read first and the rest of the commands are chosen after it -
at no extra cost, since identity was always the first command and the probe has
already run it.

**What is not configurable:** the banner words that recognise a family, the
netmiko profile a session opens with, and the order commands run in. Identity
goes first so the release is known; the fabric-wide tables go last. A file that
could reorder them could break the thing release blocks are for.

**A command you override is pinned.** A later version of netmapper will not
improve it. That is the deal; delete a line to get fixes for it again.

**`find`'s commands are in here too** - the ARP table and the two MAC tables it
reads live (0022) are commands like any other, under `fabric_engine`.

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

**A device nobody logged in to** is drawn in a dashed box, and its one line says
what is known about it: the class its host name suggests if `[roles]` names one
(`firewall?`, `access switch?` - the `?` is in the legend and means the name
said so, not the box), else the vendor from its chassis MAC, else nothing but
the reason it is unread. The role it is given also decides which row of its
group it sits in, so the ring around the fabric reads as routers, firewalls and
access switches rather than as one grey row at the bottom (0034).

---

## Every finding

Findings are annotations on the plan, not a report beside it. Each names the
devices it is about, the evidence, and what to do.

### Generic

| rule | severity | when |
|---|---|---|
| `unread-device` | warning | a device on the plan that could not be read, saying which way it failed: no answer, refused login, or read but not understood |
| `one-sided-lldp` | info | one end sees a neighbour the other does not, **and both ends were read**. At the border of a scoped run the far end was never asked, which is not a fault (0038) |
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
| `out-of-scope` | info | devices a limit kept netmapper out of, and which limit - a hop count, an area, a site, or the `[dial]` pattern that named them |
| `run-stopped` | warning | the run ended before it ran out of devices: a spent `--for` budget, a declined wave, or ctrl-C. The plan is real, there is less of it. `--continue` picks it up |
| `carried-over` | warning | a `--continue` from a plan more than six hours old: some of these devices were read then, not now |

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
