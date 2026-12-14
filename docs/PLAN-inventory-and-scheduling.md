# netmapper - scheduled plans, a shared inventory, and firewalls

**Draft implementation plan, 2026-12-14.** Not a decision record.

**Being introduced to this? Start at [§1](#1-why-this-is-happening).** The two
sections above it are the open asks, kept first so they are not buried.

Anything marked **[to confirm]** below is an assumption that has not been checked
against the estate yet.

---

## What needs you now

Nothing here blocks the phases that are already unblocked (§5). Ordered by how
much is riding on them.

**Q1 - When may a full sweep run, and does the SOC need telling first?**
*Moved here from QUESTIONS.md and put first, at your request.* This is the one
that gates the whole scheduled half of the plan, and it is not an engineering
question.

What is known: a run is bounded at 200 sessions, four at a time, stopping two
hops past the seed, and it says so before it opens anything - so a full sweep is
minutes, not an afternoon. What is not known is what your monitoring alerts on,
and whether a service account opening up to 200 sessions from one host is a
thing to do at nine in the morning or out of hours.

Three answers are needed, and they are separable:

- **The window.** An hour, or a range. It becomes the default in
  `netmapper.toml.example` rather than something each person remembers.
- **The rate.** If the SOC would rather see a slower sweep than a four-minute
  one, `workers` and `pace` already exist to do it, and a slower run costs
  nothing worth having (0021).
- **The notification.** Whether the SOC is told in advance that this will
  happen nightly under a service account, and by whom. A sweep that is
  discovered rather than announced is a conversation nobody wants to have at
  03:30.

Until this is settled, phases 1-3 proceed unaffected and nothing is scheduled.

**Q2 - The zone vocabulary.** §5.3 proposes the rules; the list of real values is
yours and the firewall owner's, and the interface test is the quickest way to
produce it. This is the only thing standing between the reader and working zone
plans, and the inventory being built right now is good timing for settling it.

**Q3 - How far along is the Check Point repository?** Whether its `prod/hosts` is
populated decides whether phase 6 starts against real entries or waits. Same
question for the load balancers, which are not in this layout yet.

**Q4 - Is `hosts` a file or a directory of files**, and does `groups` ever carry
`data`? The reader will accept both shapes; this only decides whether the group
files matter at all.

**Q5 - Does `hostname` ever carry a DNS name rather than an address?** The reader
will accept either and detect which; this is only about whether name resolution
needs to be in the path.

**Q6 - Are lab plans wanted too, eventually?** Separate runs and a separate drift
history, which the run identity work of §5.1 already makes possible - but worth
knowing now, because it is the difference between "lab is excluded" and "lab is a
second scheduled run".

**Q7 - Does the switch see both firewall cluster members over LLDP?** The §6
test. This one changes the design rather than a detail.

**Q8 - VSX / virtual systems: yes or no?** Decides whether firewalls are a
platform module or a model change.

**Q9 - Firewall credentials.** Does the service account reach the firewalls, or
is that a separate account with separate approval? netmapper has never handled
more than one credential per run, so if it is separate, that is a design change
worth knowing about now rather than in phase 6.

**Q10 - A device the inventory names that nothing in the network reports.** Dial
it anyway, or leave it drawn-but-not-read? My inclination is to dial it - being
explicitly listed is stronger evidence than a hop count - and to mark on the plan
that it was reached from the inventory rather than from the network. This affects
what `--depth` means, so it wants a deliberate answer.

**Q11 - Access control on the published directory**, and whether there is an
internal pattern to follow.

---

## Settled so far

Answered, so that nothing reads as open twice. The reasoning is in the section
named beside each.

| | |
|---|---|
| The inventory is a **Nornir** inventory, and Nornir is its primary use case | §5.2 |
| Groups are flat, one per device, and mean the vendor - so no group-to-platform mapping is needed | §5.2 |
| One git repository per device type, each split into `prod` and `lab`; the platform is declared **per source** | §5.2 |
| Credentials come from the vault in Python, never from the inventory files | §5.2, §5.4 |
| `data.category` is the zone field, and it is **mostly empty today** - which is why reporting ships before zone plans | §5.3 |
| Location stays out of the inventory; netmapper derives it from the host name, and for firewalls from the network | §5.3 |
| Firewalls will be in the inventory - `checkpoint` is one of the repositories | §6 |
| Gaia does do LLDP ("peers"), so a firewall may be reachable by the existing crawl | §6 |
| Run identity is **built** - bounds, trigger and label recorded, and drift will not compare two different questions (0044) | §5.1 |
| **fabric-weft is yours**, GitHub is canonical, and everything that uses it is your project - so the Gaia session change has a clear owner and needs no coordination | §6 |

---

## 1. Why this is happening

netmapper already solved half of a real problem. A Visio network plan is drawn
by hand, is wrong within a month, and nobody updates it because updating it is a
day's work. netmapper draws the plan from the live network instead, in one
command, read-only.

The half it did not solve: **somebody still has to run it.** A plan generated
before an audit is stale documentation with extra steps. The tool is one command
rather than a day of drawing, but it is still a manual task, and so it only
happens when somebody remembers.

Three things came out of discussing that:

- **Run it on a schedule and publish the result**, so the current plan is a
  bookmark rather than a task.
- **One big drawing of the whole network is not what people use.** What actually
  gets maintained today is one plan per *service zone*, and most of those are
  built around a firewall. So netmapper has to be able to cut the network into
  the zones this team actually works in.
- **The network cannot tell you which zone a device is in.** The naming
  convention does not carry it. That information exists only in the team's
  inventory - YAML files spread over several repositories - which is also the
  direction the team is already moving: away from ten separate config and
  inventory files, towards one source of truth.

And to draw a zone at all, netmapper has to be able to read the device that
defines the zone's edge: the firewall. Check Point first, because that is where
this estate's zone boundaries are and because the firewall owner is behind it.

---

## 2. What is being built

| | |
|---|---|
| **Scheduled runs** | Under a service account, password from the vault, on a schedule the SOC has agreed to. Manual runs keep working unchanged. |
| **The inventory as an input** | netmapper reads the team's existing YAML for the zone a device belongs to - and reports back on where that inventory is wrong or incomplete. |
| **Zone plans, published** | One nightly run, rendered per zone, written to the share, served by a webserver. Plus an index page and a "what changed last night" summary. |
| **More platforms** | Check Point first. Then verifying Junos, which is written but has never met a real device. Then Cisco. |

**What this is not**, stated now because it will be asked:

- Not monitoring and not an NMS. No red/green, no alerting, no polling. There is
  monitoring already.
- Not configuration management. netmapper only ever sends `show` commands, and
  that is enforced in three places.
- Not a replacement for the inventory. It reads the inventory and checks it. It
  never writes to it.
- Not a firewall policy tool. It will show a firewall's interfaces and the
  networks behind them. It will not show rules.

---

## 3. How netmapper works today

You give it one switch and your credentials. It logs in read-only, and because
this is an SPB fabric, that one login names every member of the fabric. It then
reads each of those, follows LLDP two hops further to whatever else it finds, and
marks everything else it heard about but could not read.

It writes one self-contained HTML file (four layers - physical, fabric, routing,
inventory - over one fixed geometry), one `.drawio` file you can edit, optional
SVGs, and a `run.json` snapshot. Two commands read that snapshot afterwards:
`drift` says what changed since the last plan, and `find` says which switch and
port an end device is on.

The constraints that shape everything below, each with a decision record behind
it: read-only forever; SSH only; no external source of truth; every output is
one file that stands alone; credentials never touch disk; and no unattended run.

The last two are what this plan changes.

---

## 4. The principle being changed

Decision 0014 says netmapper takes **nothing but credentials and a seed** - no
DCIM, no IPAM, no inventory file. The reasoning was good and still is: an export
is someone else's job, stale by an unknown amount, and depending on it means you
cannot produce a plan on the day you need one.

Reading the inventory contradicts that. So 0014 is **superseded**, not amended,
and the new record carries a replacement principle:

> **The network remains the only source of truth about itself.** The inventory
> says what exists and what people call it. The network says what is true. Where
> they disagree, the network wins and the plan says so.

Four rules make that real, and all four are testable:

1. **No field the network can answer comes from the inventory.** Model, release,
   serial, ports, addresses, neighbours, adjacencies: read from the device, or
   left blank. The inventory never fills a gap in read data.
2. **The plan is still producible without the inventory.** Every zone becomes
   `unzoned` and the result is exactly the plan netmapper draws today. A missing
   or unreadable inventory is a loud warning and a reduced plan, never a failed
   run. This is what keeps 0014's actual argument satisfied.
3. **The inventory never widens who may be dialled.** `[dial]` stays in
   `netmapper.toml`, owned by this team. The inventory may name a device and
   suggest what it is; it can never grant permission to log in to one.
   Unattended, `[dial]` is the only safety boundary there is, and it must not be
   something another team can change by committing to their own repository.
4. **The inventory is reported on, every run.** Coverage and disagreement are
   findings on the plan (§5.3). An inventory that is consumed and never checked
   is the Visio problem in a smaller box.

---

## 5. The work

| | Phase | Size | Blocked on |
|---|---|---|---|
| 1 | **Run identity** - make scheduled and manual runs safe to mix | small | **done** (0044) |
| 2 | **Inventory reader** | medium | nothing - the shape is known (§5.2) |
| 3 | **Inventory reporting**, then zone plans once the field is filled | medium | phase 2; zone plans also on the vocabulary (Q2) |
| 4 | **Scheduled runs** | small | service account, vault, **the window (Q1)** |
| 5 | **Publishing: retention and the index** | medium | phases 1 and 4 |
| 6 | **Check Point** | large | captures; the fabric-weft change is yours to make |
| 7 | **Junos verification, then Cisco** | medium | a reachable box, captures |

Phases 1-3 are useful immediately, by hand, with no server, no schedule and no
service account. That is where to start regardless of how the other answers go.

### 5.1 Run identity

**Why.** Scheduled runs and the manual runs we are keeping will share one run
store and one drift history, and the code cannot currently tell them apart.
`RunInfo.complete` exists and nothing consults it; `previous_to()` is literally
"the run immediately before this one"; and a run records its seed but *not* its
scope, although it prints the bounds before it starts.

So a manual `plan one-switch --scope seed` at 14:00 becomes the 03:00 baseline,
and that night's drift reports ~190 devices and every link with them as vanished,
then as reappeared the next night. An incomplete nightly run causes the same
thing more quietly.

**Done**, as decision [0044](decisions/0044-a-run-says-what-it-was-asked.md).

`model.Bounds` records the limits a run was given, derived from `scope.Options`
and stored by `Discovery` when the run finishes - after `--scope site` has
resolved, so it is what the run actually did. `trigger` says `manual` or
`scheduled` (`--scheduled`), and `label` names a run for finding and keeping
(`--label`). `previous_to` is gone: `store.baseline_for` returns the newest
earlier run that is both complete and comparable, plus every run it passed over
and why, and `drift` prints that above the report. `--against` still compares
any two plans you name. `netmapper runs` shows the trigger, the label and an
incomplete marker, since the information was otherwise invisible.

Comparable means the same seed and the same `Bounds.coverage` - the limits that
decide which devices can appear. Workers, pace and the time budget are excluded
deliberately: they change how long a run takes, not what it may reach.

Snapshot schema 5; a run written under 4 still loads and gets the defaults it
in fact had. Two regression tests drive the original failures end to end: an
unfinished run is passed over, and a `--scope seed` look between two sweeps no
longer reports the estate vanishing.

This was a correctness fix rather than a feature - both failures were reachable
by hand - and nothing else in this plan was safe without it.

### 5.2 The inventory reader

**Why.** The zone, which is the whole point, and a list of devices to point a run
at - including ones nothing reports over LLDP.

**The shape.** A flat mapping of devices, one block each:

```yaml
xy-02-s55-01:
  hostname: 10.2.89.87          # an ADDRESS, despite the key's name
  groups:
    - extreme-fabric-engine     # what it is - the platform hint
  data:
    category: zmi               # the zone
```

Which gives netmapper the four things it needs, and nothing it should not take:

| netmapper wants | comes from | note |
|---|---|---|
| name | the **top-level key** | the short host name |
| address | `hostname` | the key says name, the value is an address. Accept either and detect which |
| platform hint | **the source it came from** | one git repository per device type, so the source declares it |
| zone | `data.category` | **[to confirm]** - see below |

This is a **Nornir** inventory, and Nornir is its primary use case - the backup
project reads the same files. netmapper is a second reader of somebody else's
file, and that shapes every decision below: it reads what is there, forces no
change on the shape, and never writes.

**The sources.** One git repository per device type - `extreme`, `checkpoint`,
`juniper`, `cisco` - and each split by environment:

```
extreme/
  prod/{hosts,groups}
  lab/{hosts,groups}
checkpoint/
  prod/{hosts,groups}
  ...
```

Two useful consequences:

- **The platform comes from the source, not from the group names.** A device in
  the `checkpoint` repository is a Check Point box. So netmapper does not need a
  group-name-to-platform mapping at all; each source declares what it supplies.
  The Nornir group is then a free **cross-check** - a device in the `juniper`
  repository whose group says `extreme-fabric-engine` is a mistake worth
  reporting, and that costs nothing to look for.
- **`prod` and `lab` are separate sources**, which keeps a lab switch out of a
  production plan without anybody having to remember.

So a source is a directory, a platform and an environment:

```toml
[[inventory]]
path = "/opt/inventory/extreme/prod"
platform = "fabric_engine"
environment = "prod"
zone_key = "data.category"
```

Eight or so blocks rather than a glob: each one declares what it is, so a source
that cannot be read is a named error instead of a silently smaller plan. The
reader accepts `hosts` as either a file or a directory of files, because that is
cheap and the layout is still being built.

**What.** One new module, `inventory.py` - the only place in netmapper that
knows this shape. It produces a flat list of entries: name, address, zone,
platform hint, source file, and whatever else the block carried, kept verbatim so
`netmapper show` can print it as evidence.

Configured per source, because there are several repositories:

```toml
[[inventory]]
path = "/opt/inventory/core-switches/hosts.yaml"
```

**Decisions inside it:**

- **Group data is resolved, but the nesting is flat.** Groups currently carry
  the vendor and one or two global settings, each device is in exactly one
  group, and nothing nests. So the inheritance netmapper has to honour is a
  single level: host data over group data over defaults. It is still *resolved*
  rather than ignored, because a zone set once at group level must not read as
  "no zone" - that would be a silent wrong answer rather than a visible gap - but
  this is a few lines, not a resolution engine.
- **Read it with PyYAML, not by importing Nornir.** Nornir is an execution
  framework for running tasks against devices; netmapper needs four fields and
  already has its own session layer and its own read-only guard. Pulling in a
  task runner to read a YAML file is the wrong dependency, and with flat groups
  there is no inheritance subtlety left to get wrong.
- **Credentials are not in these files** - they come from the vault in Python,
  the same way netmapper's will. The reader still takes the four fields above
  and nothing else, and still warns if it ever meets a `username` or `password`
  key, because the format permits them and the guarantee should not depend on
  nobody ever adding one.
- **The zone key is configurable.** netmapper is the second reader of this file,
  so it does not get to rename anything in it:

  ```toml
  [[inventory]]
  path = "/opt/inventory/core-switches/hosts.yaml"
  zone_key = "data.category"
  ```

  If the field is renamed later, that is one line here and no release.
- **`groups` is probably a no-op for netmapper, and is read anyway.** With one
  group per device and groups meaning the vendor, a zone will never sensibly be
  set at group level - "every Extreme switch in prod is in zone X" is not a true
  sentence. So the group files are read defensively, to honour a `category` that
  does appear there and to run the cross-check above, and the expectation is that
  they contribute nothing. That expectation should be stated rather than assumed,
  because it is the kind of thing that quietly stops being true.
- **PyYAML becomes a dependency.** Fine on the jump host, which has the internal
  pip mirror. Not free for the self-extracting bundle, which vendors nothing -
  PyYAML joins netmiko and paramiko as "the jump host's own", and the unpacker
  should say so the way it already reports whether it found fabric-weft.
- **netmapper does not fetch.** No git, no network. It reads paths on disk. The
  scheduled wrapper does the `git pull`, the same way it fetches the password
  from the vault. netmapper stays a tool rather than a pipeline.
- **The inventory is still being built, so netmapper must not become a reason
  it cannot change.** Keys are configured, the platform is declared per source,
  and nothing in netmapper requires a particular field to exist. The one thing
  worth asking of it in return is that the zone vocabulary be closed (§5.3).
- **An unexpected shape is a loud error**, naming the file and the key. An absent
  zone field and an unparseable one look identical downstream, so the reader must
  not let the second one pass as the first.
- **Matching entries to real devices** is where the bugs will be: short name
  versus FQDN, case, and a device whose inventory name differs from its
  configured host name. Match on address as a second axis, and *report* a name
  mismatch rather than silently preferring one - that disagreement is exactly what
  this is for.

**The field is mostly empty today.** That is the single most important fact
about this phase, and §5.3 is where it is dealt with.

### 5.3 Zones: the concept, the plan, and reporting back

**`data.category` is mostly empty today.** So there is no zone data to read yet,
and that reorders the work: netmapper cannot draw zone plans until the field is
populated, and populating it by hand across the whole estate is the kind of task
that does not get finished.

The way out is that **netmapper produces the worklist for filling it.** Phases 1
and 2 ship in this order:

1. the reader, and the coverage reporting below - which needs no zone data at all
   and immediately answers *"which devices are in no zone, and which devices in
   the inventory were never seen"*;
2. that list, written as a file somebody can work from, not just a finding on a
   drawing;
3. the inventory gets filled, using it;
4. zone plans light up, because the data is now there.

netmapper is the tool that bootstraps the data netmapper needs. That is worth
saying out loud, because it means step 1 has value on day one even though nobody
can draw a zone plan yet.

#### What belongs in the field

A proposal, since the vocabulary is open. Four rules:

- **One value per device, and every device has one.** Not a list, to start. A
  device with no zone is a *finding*, not a value - so "unzoned" never becomes a
  legitimate-looking answer that hides a gap.
- **A zone is a security or service zone, and nothing else.** Specifically not
  location, not function, not vendor - netmapper already gets all three from
  elsewhere: location from the host name, function from the `[roles]` patterns,
  vendor from the Nornir group. A field that carries two ideas produces a mixture
  of zone plans and site plans filed under one name.
- **The vocabulary is closed and written down.** A declared list, so a typo is an
  error rather than a brand-new zone with one member in it. Free-text zone fields
  reliably grow `extranet`, `Extranet` and `extra-net` inside a year, and each of
  those is a plan.
- **The test for whether a value is really a zone: can you name the firewall
  interface that fronts it?** If yes, it is a zone. If no, it is probably a
  location or a role wearing a zone's clothes.

That last rule is the useful one, and it is what makes the whole thing
verifiable rather than merely declared. The zone vocabulary stops being invented
and starts being *derived from the firewall configuration* - which is also the
thing the firewall owner already maintains. And once netmapper can read the
firewalls (phase 6), it can check the claim: every device in zone X should
actually sit behind the interface that defines X, and one that does not is a
finding worth reading.

It also answers the branch question on its own. If each branch terminates on its
own firewall interface or VPN endpoint, each branch is a zone. If every branch
arrives behind one interface, they are one zone, and *location* - which is
already in the host name - is what tells them apart.

So a starter shape, to be filled in with the real names: one value per
firewall-fronted zone, plus an explicit value for the backbone or fabric itself,
which sits behind no firewall interface and is otherwise the one part of the
estate that would end up unzoned by default. A separate management or
out-of-band network, if there is one, is its own zone by the same test.

#### Location stays out of the inventory

Agreed, and netmapper does not need it there. For everything whose host name
carries the site, netmapper already derives it and has done from the start.

Firewalls and load balancers are the exception, because their names do not carry
a site. **netmapper should infer their location from the network rather than ask
the inventory for it:** a firewall cabled only to switches at `gx-11` is at
`gx-11`. That is exactly the kind of inference this tool is built to make and to
label - it would be marked as inferred, not asserted, the same way a role guessed
from a name is drawn with a `?`. Where the evidence is ambiguous - a firewall
genuinely spanning two sites - it stays unplaced and says so, which is the honest
answer and one the plan already knows how to draw.

The alternative, if that proves too loose in practice, is a `[[site]]` pattern in
`netmapper.toml` for the firewall naming scheme. That mechanism already exists
and is already how site labels get friendly names. Either way, nothing new goes
into the shared inventory.

#### Zones in the plan

**Zones are a selection axis, not a grouping level.** The plan already groups by
site and then by SPB area; a third nesting axis on one canvas is unreadable. So a
zone plan is *the devices in zone X, grouped by site and area as usual*. The
geometry code is untouched, and `--per-zone` reuses the same path `--per-site`
already uses. A device in a neighbouring zone that is cabled into this one is
still drawn, the way a cross-site link is drawn today.

Zones limit **what is drawn**, not what is read: one nightly sweep rendered
several ways. A per-zone *read* would multiply logins by the number of zones.

#### Reporting back

The highest-value, lowest-cost item in this plan, and - now that the field is
empty - the part that has to ship first. Findings are already annotations on the
plan, so most of this is new rules in an existing pattern:

- **Coverage, every run, on the plan and on the index.** *"The inventory names
  212 devices; this run read 198 of them; 14 named in the inventory were never
  seen; 23 devices seen are in no zone."*
- **The gap list as a file**, not only as a finding: the devices seen but not in
  the inventory, and the devices in the inventory with no zone, in a form
  somebody can actually work down. This is what makes §5.3's step 2 real.
- **A device whose zone disagrees with its neighbours' zones.** Either the file
  is stale or something is cabled somewhere surprising. Both are worth a look.
- **A device named in a source but never seen.** Decommissioned, misnamed, or
  unreachable - netmapper cannot tell which, and should say that rather than
  pick.

That turns this from "netmapper consumes the inventory" into "netmapper finds the
holes in it", which is the argument for the source-of-truth direction generally.

### 5.4 Scheduled runs

**Credentials need no code.** `netmapper` already refuses anything
password-shaped on disk, and already reads `NETMAPPER_PASSWORD` with
`--no-prompt`. So the vault integration is a wrapper script and netmapper never
learns what a vault is. The same wrapper does the inventory's `git pull`.

**What unattended actually changes:**

- `--confirm` is meaningless with nobody there to answer, which is why rule 3 of
  §4 exists: `[dial]` becomes the only safety boundary.
- An unattended run should be **opted into explicitly** - a flag or a config key
  - rather than merely happening because cron called it.
- `--continue` stays human-only. It merges two moments in time and warns about
  it; unattended, nobody reads the warning.
- **Exit codes.** `plan` exits 1 when something critical is on the plan, which
  under cron means a mail every night until it is filtered. Needs a quiet mode:
  succeed unless the *run* failed, and report findings through the artifacts and
  the index.
- **A lock**, so a person's run and the scheduled run cannot interleave against
  one store. The scheduled one yields.
- **`prod` and `lab` in the inventory are a labelling boundary, not a safety
  boundary.** If a lab switch is cabled to production anywhere, the LLDP crawl
  will walk into it whatever the inventory says, because discovery follows cables
  and not files. The only thing that actually stops a nightly run entering the
  lab is `[dial]`, or a scope limit. So the scheduled prod run should say so
  explicitly rather than rely on reading only the prod sources - and it is worth
  checking, on the first run, whether the crawl reaches anything in lab at all.

### 5.5 Publishing: retention and the index

Rendered artifacts go to the share, not the server. That gives two genuinely
different lifetimes:

| | Where | Kept |
|---|---|---|
| `run.json` | the server's run store | short: N nights, plus labelled runs forever. drift's input, the machine's business |
| HTML / drawio / SVG | the share | nightly for a fortnight, weekly for a quarter, monthly kept, labelled kept |

**Serve the share, keep one copy.** netmapper can already write artifacts
wherever it is pointed. Serving the server's own directory *and* copying to the
share would mean two truths about which plans exist.

**The webserver is not netmapper's.** netmapper writes files and an index page;
whatever already serves files serves the directory. A broken webserver then
cannot produce a broken plan, and netmapper gains no dependency and no listening
socket.

**Access control is a decision, not a detail.** A served plan carries every host
name, address, serial and the whole topology - and, after phase 6, the firewall
interfaces. On a share you inherit the share's permissions; on an internal
webserver the default outcome is none at all. Settle this before the first
nightly run. Anonymising is not the answer here: an anonymised zone plan is
useless to the firewall team.

**The index page** is what makes this a product rather than a directory of 40
timestamped files. One new renderer, self-contained like the rest, listing: the
runs with their bounds and whether they completed; the whole plan and each zone
and site as links; the inventory coverage line; the findings; and - the thing
actually worth reading daily - **what changed last night**. The drawings are what
people ask for; the change list is what saves work.

### 5.6 Check Point

See §6, which is the whole of it.

### 5.7 Junos, then Cisco

**Junos is written and has never met a device.** Its parsers were built from
Juniper's own documentation and are labelled as such everywhere they surface. The
inventory will, for the first time, give us a list of the Junos boxes to point a
run at. Decision 0031 already names exactly what the first real session must
confirm - the driver, the paging command, the column layouts, and whether this
estate's boxes report the model string the code expects. That is short,
high-value work and it should come **before** Cisco, because the code already
exists and is currently unproven.

**Cisco** needs parsers and captures like any new family, but unlike a firewall a
Cisco switch *extends* the map rather than annotating it, and CDP would show us
things LLDP does not. It is the platform that most improves coverage, and it is
last only because nothing is blocked on it.

---

## 6. Firewalls

### What changed in my understanding

I previously wrote that a Check Point gateway cannot be found over LLDP at all,
and that the inventory was therefore the only way to reach one. **That was
wrong.** Gaia does do LLDP - Check Point calls the neighbours *peers* - so a
firewall may well be reachable by the crawl netmapper already does.

This matters, because it moves the inventory back to being what was originally
asked of it: the **zone label**, and a list of devices for the cases discovery
misses. It is not the only road to the firewalls.

### The active/standby question, which is the real one

The cluster runs active/standby, and **only the active member sees LLDP peers**.
The open question is the other direction: *does the switch see both members?*

It matters because it decides what a firewall pair looks like on a plan:

- **If the switch reports both**, netmapper reaches both the way it reaches
  anything else, and the standby is a device it can then try to log in to.
- **If the switch reports only the active**, the standby is invisible to
  discovery, and the only way it appears on a zone plan at all is because the
  inventory names it. A zone plan that silently omits the standby firewall is
  exactly the kind of confident, incomplete picture this tool exists not to
  produce.

**This is a two-command test on the estate and it settles the design.** On a
switch in front of a firewall pair:

```
show lldp neighbor
```

and the same on the switch facing the other member. What we need to know: do both
cluster members appear, or only one? If only one, does it move when the cluster
fails over?

Until that is answered, the plan assumes **the standby may be invisible**, which
is the safe assumption: it means the inventory stays load-bearing for firewalls,
and it means a firewall pair gets drawn from two sources rather than one.

### What a firewall contributes to a plan

Not much topology, and that is fine. Expect identity, interfaces with their
addresses and state, and the routing table - and **no useful crawling onward**,
because what is behind a firewall is another zone by definition.

What it contributes is exactly what a zone plan needs: *this is the boundary,
these are its interfaces, these are the networks behind each one.* The switches
behind it are what netmapper already draws well, and they are the half that
actually changes.

Worth saying to whoever reads the first zone plan: the current Visio zone
drawings presumably show policy context too. netmapper will give the interfaces.
It will not give rules, and should never try.

### The blocker nobody has hit yet

Gaia's shell disables output paging with `set clienv rows 0`. That is a `set`,
and netmapper refuses any command that does not begin with `show` or `display` -
as does the shared session layer.

This is legitimately a **session setup** command rather than a command netmapper
sends, so it belongs in the platform profile next to the equivalent VOSS and
Junos commands. But it needs a path that is explicitly separate from "commands
netmapper may run", and it needs the shared library's guard to permit it
deliberately rather than by accident.

That is a change and a decision in **fabric-weft**, not here. It is no longer a
coordination problem: fabric-weft is yours, GitHub is canonical, and everything
that depends on it is your own project - so the decision and the push are the
same person's. What is left is making the change, not agreeing who may.

Note what it does *not* loosen: netmapper's own command guard stays exactly as
it is.

### Model questions

- **Does the plan draw the cluster, the members, or both?** The existing vIST
  pairing - two switches that are each other's partner - is the nearest concept
  and is probably the right shape, but it is a model decision.
- **VSX.** If this estate runs virtual systems, one appliance is many logical
  firewalls, each very plausibly in its own zone. That makes a `Device` the wrong
  granularity, which is a model change rather than a platform module - the
  difference between phase 6 being large and being much larger. **[to confirm]**
- **The management API.** Check Point has a REST API that would hand over
  interfaces, clusters and topology far more reliably than reading command
  output. It is also a flat contradiction of "SSH only", a second credential and
  a different trust model. **Recommendation: not for v1**, named in the record as
  considered and declined, because somebody will ask.

---

## 7. What is needed, and from whom

This is the critical path. Code cannot be written against output nobody has seen:
the rule in this project is that invented command output is never acceptable, and
a parser built from documentation gets labelled as unproven everywhere it
surfaces. That rule is why Junos is still marked "read it, do not act on it".

### Captures

Per platform, from one real device each. **Anonymised is fine** - no real MACs or
addresses are needed. What matters is the header, the footer, the column layout,
and one row of every kind the table can produce. **Full tables, not trimmed
ones**: what breaks a parser is the second-page header, the continuation line and
the "Total entries" footer, none of which appear in a five-row sample.

| Platform | From | What |
|---|---|---|
| **Check Point** | the firewall owner | version / system info; interfaces with addresses and state; the LLDP peers table; the routing table; and whatever Gaia's own hardware or asset command is. From **both** an active and a standby member, so we can see the difference. |
| **Juniper** | whoever runs the SRXes | `show version`, `show interfaces terse`, `show lldp neighbors` - from a real box, to replace documentation-derived fixtures that have never been checked |
| **Cisco** | later | version, interfaces, LLDP and CDP neighbour tables |
| **Switches** | - | one `show lldp neighbor` from a switch facing each firewall cluster member, for the §6 test |
| **ERS** | - | still outstanding from before: full `show mac-address-table` and `show arp-table`, which is what would let `find` work on the access layer |

### Answers

The zone vocabulary (§5.3), which is the one thing blocking zone plans; the
service account and its vault entry; whether it reaches the firewalls at all or that
needs a second credential; the SOC's view on a nightly sweep; and the questions
in §9.

---

## 8. Risks

1. **A stale inventory becomes authoritative.** This plan takes a file that is
   known to be incomplete and publishes conclusions from it nightly. The
   reporting in §5.3 is the entire mitigation. **Do not ship zones without it.**
2. **The picture moves between nightly runs.** Deterministic layout is what makes
   two plans comparable, but one new access switch can re-wrap a row and shift
   the whole drawing. Nobody noticed at audit cadence; at nightly cadence someone
   will report it as a bug. Worth deciding knowingly now rather than being
   surprised.
3. **Published plans are an exposure change.** Not engineering, and not optional.
4. **A standby firewall silently missing from a zone plan** (§6). The test closes
   this; until then it is the reason the inventory stays load-bearing.
5. **Scope creep into monitoring.** The moment there is a web page, someone will
   want red/green and alerting. The line belongs in the record before the first
   request arrives.
6. **Check Point is not startable from this repository.** It needs captures and a
   decision in fabric-weft. Phases 1-5 are not blocked by it and should not wait.

---

## 9. Decision records this needs

Written alongside the phases, not afterwards. Most of what looks arbitrary in
this repository is load-bearing, and the next person needs the reasons.

| | |
|---|---|
| supersedes **0014** | the inventory as an input, with the replacement principle and the four rules of §4 |
| supersedes **0021** | unattended runs: service account, vault, the hours, and `[dial]` as the only remaining safety boundary |
| amends **0011** | Check Point and Cisco are in scope after all |
| new | the inventory: its shape, its sources, and what netmapper does when they disagree |
| new | zones as a selection axis rather than a grouping level |
| new | run identity: bounds and completeness recorded, and what drift may compare |
| new | retention, the two lifecycles, and the published directory |
| new | Check Point: what is read, what is not, and how a cluster is drawn |
