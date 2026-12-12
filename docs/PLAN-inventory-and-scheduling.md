# Plan - the inventory, scheduled runs, and firewalls

**Draft, 2026-12-12.** Not a decision record. This is the shape of the work
discussed with the owner and the firewall owner, in the order it should be done,
with the questions that block each part named where they bite.

Three threads, and they are not independent:

1. **Scheduled runs**, under a service account with the password from a vault,
   publishing to a share that a webserver serves.
2. **An inventory as an input** - the team's existing YAML, spread over several
   repositories - for the zone a device belongs to, and for devices the network
   itself will not reveal.
3. **More platforms**, Check Point first, then Cisco, and a real Junos
   verification.

Thread 2 is the hinge. Thread 1 without it produces the same single drawing on
a timer, and thread 3 is not reachable without it - see §2.

---

## 1. The principle that breaks, and what replaces it

0014 says: *netmapper takes nothing but credentials and a seed. No DCIM, no
IPAM, no inventory file, no spreadsheet.* The reasoning was sound and is worth
re-reading: an export is someone else's job, stale by an unknown amount, and its
absence blocks the tool completely.

This plan contradicts it. Not partially - it makes an inventory file an input to
discovery. So 0014 does not get amended, it gets **superseded**, and the new
record has to carry a replacement principle rather than just an exception.

The replacement principle, which every part of this plan is built to honour:

> **The network remains the only source of truth about itself.** The inventory
> says what exists and what somebody calls it. The network says what is true.
> Where they disagree, the network wins and the plan says so.

Three concrete rules follow, and they are testable:

- **No field the network can answer comes from the inventory.** Model, release,
  serial, ports, addresses, neighbours, adjacencies: read, or blank. The
  inventory never fills a gap in read data. A device the inventory describes and
  netmapper could not read is an 0005 evidence node like any other, carrying the
  inventory as its source.
- **The plan is still producible without the inventory.** Every zone becomes
  `unzoned`, firewalls fall out of the run, and what is left is exactly the plan
  netmapper draws today. A missing or unreadable inventory is a loud warning and
  a degraded plan, never a failed run. This is what keeps 0014's actual
  argument - *a plan you cannot produce on the day you need one* - satisfied.
- **The inventory is reported on, every run.** Coverage and disagreement are
  findings on the plan (§5). A file that is used and never checked is the Visio
  problem in a smaller box.

### Decision records this plan needs

| Record | What it does |
|---|---|
| supersedes **0014** | the inventory as an input, with the principle above |
| supersedes **0021** | unattended runs: service account, vault, the hours, and that `[dial]` is now the only safety boundary |
| amends **0011** | Check Point and Cisco are in scope after all; 0011's own closing line ("either comes back in an afternoon if a firewall needs walking") anticipated this |
| new | the inventory's shape, and which repository owns it |
| new | zones as a selection axis, not a grouping level |
| new | run identity: scope and completeness recorded, and what drift may compare |
| new | retention, and the two lifecycles |
| new | Check Point: what is read, what is not, and the cluster/VSX model |

Writing these is part of the work, not paperwork after it. Most of what looks
arbitrary in this repository is load-bearing, and the next person needs the
reasons.

---

## 2. Why the firewalls force the inventory

A Check Point gateway running Gaia is not an LLDP neighbour of the switch in
front of it in any way netmapper can rely on. So:

- `collect` reaches new devices only through `Claim`s from a device it already
  read - LLDP, IS-IS, vIST, MLT, route and ARP hints (`platforms/base.py`).
- A Gaia gateway produces no LLDP claim, and the switch in front of it reports
  it, at best, as a MAC and an address on a port: an 0005 evidence node.
- `Discovery.run(seed)` takes **one** seed.

So there are exactly two ways to read a firewall, and neither exists today:

- **a) the inventory supplies additional seeds** - each with a platform hint, so
  it is dialled as what it is (0032's mechanism, driven by a file instead of a
  neighbour's LLDP description);
- **b) netmapper promotes an evidence node to a dial candidate** based on an
  address the switch's ARP table gave it, guessing the platform.

(b) is worse in every way: it guesses, it has no name, and it would dial
addresses nobody listed. **(a) is the design.** Which means the inventory is
load-bearing for thread 3, and thread 3 is what the firewall owner is supporting
the idea for.

It also means `Discovery` grows a real feature: **a run has a seed and a set of
inventory-supplied additional roots.** The seed stays what it is - the switch the
walk measures distance from - and roots are dialled directly without being
reached. Hop counting needs a rule for them: an inventory root is at its own
distance 0, or it inherits the distance of whatever read device claims it. The
second is better and matches 0037 ("a roster is not a distance"), but it means a
root nothing reports stays unplaced, and `_unplaced_gate` already refuses those.
**This needs settling before implementation** - see Q7.

---

## 3. Phase 0 - run identity (do this first, it is a correctness fix)

Scheduled runs plus the manual runs the owner wants to keep will share one run
store and one drift history, and the code cannot currently tell them apart.

Verified in the code:

- `store.previous_to()` is "the run immediately before this one". No
  completeness check.
- `RunInfo.complete` exists (`model.py:358`) and **nothing consults it**.
- `RunInfo` records `seed`, `stopped`, `continued_from` - but **not the run's
  scope**, although `plan` prints the bounds before it starts.

Two failures follow, and the second is the more likely:

- An incomplete nightly run becomes the next night's baseline, and that night's
  drift is noise.
- A manual `netmapper plan one-switch --scope seed` at 14:00 becomes the 03:00
  baseline. Drift then reports ~190 devices and every link with them as
  vanished, then as reappeared the next night.

### Work

1. **Record the bounds in `RunInfo`.** The numbers already exist and are already
   printed; they are just not stored. Scope preset, `max_hops`, `expand_hops`,
   `areas`, `sites`, `read_fabric`, `max_sessions`, and (new) the zones and the
   inventory revision the run used.
2. **Tag the run**: `trigger: "manual" | "scheduled"`.
3. **`previous_to` becomes `baseline_for`**: the most recent run that is
   complete *and* of comparable scope. "Comparable" needs a definition rather
   than a heuristic - the honest one is **equal bounds**, with anything else
   requiring `--against` explicitly.
4. **`drift` names the run it used and why**, including when it skipped runs and
   what it skipped. A drift report that silently chose its own baseline is the
   bug this phase exists to prevent.
5. **A pinnable run**: a label on a run, so "since the quarterly audit" is
   possible and so retention can keep it forever (§7).

Schema change to `run.json`. `SCHEMA_VERSION` exists; note that QUESTIONS.md
records the snapshot is deliberately *not* an interface yet - this phase is
inside that freedom, and the day the webserver's index reads it, it becomes one.

**Size:** small. A day or two, mostly tests. Nothing else in this plan is safe
without it.

---

## 4. Phase 1 - the inventory reader

### What it is

The team's existing YAML, in several repositories, checked out on the jump host.
The owner's constraint is explicit: **no file of netmapper's own.** netmapper
reads what is already there.

Consequences accepted:

- **PyYAML becomes a dependency.** The jump host has an internal pip mirror, so
  this is fine for an installed copy. It is *not* free for the bundle (0033):
  the bundle vendors nothing, and netmiko and paramiko are already "the jump
  host's own". PyYAML joins that list, and the unpacker should say so the way it
  already says whether it found fabric-weft.
- **netmapper does not fetch.** No git, no network. It reads paths. The
  scheduled wrapper does the `git pull`, the same way it fetches the password
  from the vault. This keeps "no call leaves the host" intact and keeps netmapper
  a tool rather than a pipeline.
- **The inventory's shape is not netmapper's to define, and that is a risk.**
  If a repository reshapes its YAML, netmapper breaks - and silently, because an
  absent zone field and an unparseable one look identical downstream. So the
  reader **validates and complains loudly**: an unknown shape is a named error
  with the file and the key, not a device quietly missing a zone.

### Module

New: `src/netmapper/inventory.py`. It is the only place that knows the YAML
shape, and it produces one flat, netmapper-shaped thing:

```python
@dataclass(frozen=True)
class Entry:
    name: str                   # the host name as the inventory spells it
    address: str = ""           # if the file carries one
    zone: str = ""              # the field this whole thread exists for
    platform: str = ""          # a hint, for dialling (0032)
    role: str = ""              # if the file says; else names.py decides
    site: str = ""              # if the file says; else site.py decides
    source: str = ""            # which file and which repository, for evidence
    extra: Mapping[str, str] = ...   # kept, unparsed, for `show`

@dataclass(frozen=True)
class Inventory:
    entries: tuple[Entry, ...]
    sources: tuple[Source, ...]      # path, revision if cheaply available, count
    problems: tuple[str, ...]        # what did not parse, named
```

Configuration in `netmapper.toml`, several sources because there are several
repositories:

```toml
[[inventory]]
path = "/opt/inventory/core-switches/devices"   # a file or a directory
```

Rules the reader needs, each of which is a real case:

- **A device in more than one source.** Will happen. Either the sources are
  ordered and the first wins, or a conflict is an error. Ordered-and-first-wins,
  with a warning naming both files, is the usable one.
- **A device with no zone.** Will happen - the owner said some devices are not
  in there at all. `unzoned`, and counted.
- **A device in more than one zone.** Needs an answer; see Q4.
- **A name the network never produced**, and a device the network produced that
  the inventory never named. Both are coverage findings (§5), not errors.

### Matching inventory to reality

The reader produces names. `collect.Index` resolves by system id, name, handle
and address (`collect.py:123-193`). Matching has to be careful and is where the
bugs will be:

- Short name versus FQDN - `model.short_name` exists and is the right tool.
- Case.
- A device whose inventory name and whose configured host name differ. Match on
  address as a second axis, and **report** a name mismatch rather than silently
  preferring one: that is exactly the disagreement the inventory wants to learn
  about.

**Size:** medium, and it is almost all edge cases rather than structure. Blocked
on Q1 (the schema) - I cannot write the reader against a shape I have not seen.

---

## 5. Phase 2 - zones, and reporting on the inventory

### Zones are a selection axis, not a grouping level

`site.py` already nests site (outer) × SPB area (inner). A third nesting axis on
one canvas is unreadable. So:

> A zone plan is **the devices in zone X, grouped by site and SPB area as
> usual.**

This means `site.py` is untouched, and `--per-zone` reuses the `_only()` path
that `--per-site` already uses in `cli.py:519`. The zone is a filter over one
run's devices, and nothing about the geometry changes.

Two flags, mirroring what exists:

- `--zone NAME` (repeatable) - render only these zones.
- `--per-zone` - the whole plan, plus one set of artifacts per zone. Exactly
  what `--per-site` does, for the axis people actually maintain plans along.

A device in a zone the plan is not rendering, but cabled to one that is, stays
drawn as its neighbour - the same way a cross-site link is drawn today.

### `--scope zone`?

Tempting and probably wrong for v1. `--scope` limits **what is read**; zones
should limit **what is drawn**, because one nightly sweep rendered N ways is the
whole point (§6) and a per-zone *read* would multiply logins by N. A zone as a
read limit can come later if someone wants a cheap single-zone manual run.

### Reporting on the inventory - the part that keeps it alive

This is the highest-value, lowest-cost item in the whole plan, and it is what
makes reusing the team's shared YAML better than a file of netmapper's own.
Findings are already annotations on the plan (DESIGN §7), and `rules.py` is
where they live.

**Coverage**, every run, one finding and one line on the index:

> the inventory names 212 devices; this run read 198 of them; 14 named in the
> inventory were never seen; 23 devices seen are in no zone.

**Disagreement**, as rules:

- `zone_disagrees` - a device the inventory puts in zone A whose every neighbour
  is in zone B. Either the file is stale or something is cabled somewhere
  surprising. Both are worth a look, and this is the rule the firewall owner
  will care about most.
- `inventory_name_mismatch` - matched on address, names differ.
- `inventory_absent` - a read device no source names. The honest "your source of
  truth has a hole here", generated by the tool that found the hole.
- `inventory_unseen` - named in a source, never seen by any run. Decommissioned,
  misnamed, or genuinely unreachable; netmapper cannot tell which, and should
  say that rather than pick.

The last two are the ones that turn this from "netmapper consumes the inventory"
into "netmapper improves it", which is the argument for the single-source-of-truth
direction the team has chosen.

**Size:** small-to-medium, and mostly `rules.py`, which is a well-worn pattern
in this repository.

---

## 6. Phase 3 - scheduled runs

### Credentials: no code

`config.py` already refuses anything password-shaped on disk;
`NETMAPPER_PASSWORD` and `--no-prompt` already exist. So the vault integration
is a wrapper script, and netmapper never learns what a vault is:

```bash
NETMAPPER_PASSWORD="$(vault read -field=password ...)" \
  netmapper plan "$SEED" --no-prompt --out-dir /share/netmapper/...
```

Keep it that way. The wrapper also does the `git pull` of the inventory
repositories, and it is the right place for both because both are the estate's
business and neither is netmapper's.

### What unattended changes

- **`--confirm` is meaningless.** Nobody is there to answer. So `[dial]` stops
  being a convenience and becomes the only safety boundary, and the superseding
  record for 0021 has to say that in those words.
- **An unattended run should be opted into explicitly**, not merely happen
  because cron called it. A `[schedule] unattended = true` in config, or a
  `--unattended` flag that is required when there is no TTY, so that a scheduled
  run is a thing somebody wrote down rather than a thing that works by accident.
- **`--continue` stays human-only.** 0043's six-hour staleness warning exists
  because a continued run merges two moments; unattended, nobody reads the
  warning.
- **Exit codes.** `plan` exits 1 when something critical is on the plan. Under
  cron that mails you nightly until it is ignored. Needs a quiet mode: succeed
  unless the *run* failed, and report findings through the artifacts and the
  index instead.
- **A lock.** A person's run and the cron run must not interleave against one
  store. A lock file in the run store, and the scheduled run yields to a human
  one rather than the reverse.

### What it does not change

Manual runs. `netmapper plan <seed>` keeps working exactly as now, which the
owner asked for explicitly. Phase 0 is what makes the two coexist safely.

**Size:** small in netmapper (flags, lock, quiet mode), and the rest is a
wrapper script plus whatever the team's scheduler is.

---

## 7. Phase 4 - publishing: retention and the index

### Two lifecycles, decided by where the files live

The owner's call is that rendered artifacts go to the share, not to the server.
That simplifies this, because the two things now have genuinely different
lifetimes:

| | Where | Retention |
|---|---|---|
| `run.json` | the server's run store | short: N nights, plus pinned runs forever. drift's input, the machine's business |
| HTML / drawio / SVG | the share | tiered: nightly for a fortnight, weekly for a quarter, monthly kept, pinned kept |

**Serve the share. Keep one copy.** `--out-dir` already writes artifacts
wherever it is pointed (`cli.py:581`). If the webserver served its own directory
*and* the files were copied to the share, there would be two truths about which
plans exist and the index would describe one of them.

### The webserver is not netmapper's

DESIGN §9 says no web server, and that holds. netmapper writes files and an
index page; nginx (or IIS, or whatever is already there) serves the directory.
A broken webserver then cannot produce a broken plan, and netmapper gains no
dependency and no listening socket.

**Access control is a decision, not a detail.** A served plan carries every host
name, serial, address and the whole topology, plus - after thread 3 - the
firewall interfaces. On a share you inherit the share's ACLs; on an internal
nginx the default outcome is no authentication at all. Settle this with whoever
owns security *before* the first nightly run, not after. `anonymize` exists and
is not the answer here: an anonymised zone plan is useless to the firewall team.

### The index page

A directory of 40 timestamped HTML files is not a product. One new renderer,
`render/index.py`, in the same style as the rest: self-contained, no CDN, no
fetches.

What it lists:

- the runs, newest first, with their bounds, their trigger, and whether they
  completed;
- per run, the whole plan and each zone and site, as links;
- **what changed last night** - the drift summary, inline. This is the thing
  that is actually worth reading daily; the drawings are what people ask for,
  and the change list is what saves work;
- the inventory coverage line from §5;
- the findings, folded by rule the way the HTML plan already folds them.

### Stable URLs versus 0019's names

0019 names every file `plan-<site>-<stamp>.<kind>` so several can sit in one
share folder without colliding. A bookmark wants `/netmapper/latest`. These
conflict mildly. Resolution: **the timestamped files stay the archive, and the
index is the stable URL.** If a stable per-zone URL is wanted as well, write a
`latest/` copy alongside rather than renaming the archive. Worth a decision
record, because it is the kind of thing that gets "fixed" later by someone who
has not read 0019.

**Size:** the index is a medium piece of work - it is a new renderer, and
getting it to be genuinely useful rather than a file listing is most of it.
Retention is small. The access-control question is not engineering.

---

## 8. Phase 5 - Check Point

Focus number one, and the firewall owner is behind it. 0011 dropped Check Point
for the right reason at the time - nobody asked, and there was no capture - and
its own closing line said either firewall "comes back in an afternoon if a
firewall needs walking". That afternoon is now, with one correction: it is not
an afternoon, because of the session layer.

### What netmapper gets from a firewall, honestly

Not much topology, and that is fine. Expect: identity (host name, version,
appliance model, serial), interfaces with their addresses and state, and the
routing table. Expect **no neighbour discovery at all**. So:

- A Check Point gateway is a **leaf that annotates the map, not a node that
  extends it.** It will not find anything new.
- What it contributes is exactly what a zone plan needs: *this is the boundary,
  these are its interfaces, these are the networks behind each one.* The
  switches behind it are what netmapper already draws well, and they are the
  half that actually changes.
- The current zone drawings presumably show the firewall's interfaces and
  policy context. netmapper will give the interfaces. It will not give policy,
  and should never try - that is not what this tool is.

### The blocker nobody has hit yet: paging and the read-only guard

Gaia's clish disables paging with `set clienv rows 0`. That is a `set`.

- netmapper's `commands.check()` requires every command to start with `show` or
  `display` (`commands.py:47-85`). A `set` is refused.
- fabric-weft's session layer has its own read-only guard (0002, 0017).

The paging command is a **session setup** command, not a command netmapper
sends, so it belongs to the platform profile in fabric-weft, next to VOSS's
`terminal more disable`. But it needs a sanctioned path that is distinct from
"commands netmapper may run", and it needs fabric-weft's guard to permit it
deliberately rather than by accident. **This is a fabric-weft change and a
decision there, and it is on the critical path for Check Point.** See Q8.

Note what this does *not* loosen: the catalogue's `VERBS` guard stays exactly as
it is. The three locks of 0002 are not being opened; one narrow, named,
profile-owned setup command is.

### The work, in order

1. **Captures first.** 0010 and 0031 are unambiguous: no invented command
   output. The firewall owner provides real output, anonymised, full tables
   rather than trimmed ones (0031's note about second-page headers and footers
   applies exactly). Until then nothing is written. See Q9.
2. **Parsers in fabric-weft**, not here (0004, 0017, 0024). Note fabric-weft's
   known defect from 0031: `parse()` is keyed on command text alone, and
   `show version` and `show route` exist on several families with different
   output. Check Point parsers get exported by name, as the ERS and Junos ones
   are.
3. **A Gaia session profile in fabric-weft**: netmiko driver, the paging
   command of §8, and `verified=False` until a real box has been read.
4. **`platforms/checkpoint.py`** here: `probe`, `identifies()`, `collect()`.
   Small, and the interface is already the right shape.
5. **`[dial]` and `[roles]`.** `netmapper.toml.example` currently ships
   `never = ["fw-???-???*"]`, which is correct today and wrong the day this
   lands. The example changes, and the superseding record says why.
6. **Routes.** Same concern as the SRX in 0031: a gateway with a full table is
   large. Start with the summary that 0026 already reads, and let `--with-routes`
   carry prefixes. Do not write a parser for a table nobody has sent a capture
   of.

### Model questions that are not details

- **ClusterXL.** Two members, one cluster, one virtual address. Does the plan
  draw the cluster, the members, or both? The vIST pairing in `model.py` is the
  nearest existing concept and is probably the right shape, but it is a model
  decision. See Q5.
- **VSX.** One appliance, many virtual systems, each with its own interfaces and
  very plausibly its own zone. If this estate runs VSX, `Device` is the wrong
  granularity and this is a genuine model change rather than a platform module.
  See Q5.
- **The management API.** Check Point has a REST management API that would hand
  over interfaces, clusters and topology in one call, far more reliably than
  scraping clish. It is also a flat contradiction of 0002 (SSH only), a second
  credential, and a different trust model. **Recommendation: not for v1.** Worth
  naming in the record as the thing that was considered and declined, because
  somebody will ask.

**Size:** large, and gated on captures and on the fabric-weft paging decision.
Not startable from this repository alone.

---

## 9. Phase 6 - Cisco, and verifying Junos

Deliberately last.

- **Cisco.** `VERBS` already allows `show`; IOS and NX-OS speak LLDP and CDP.
  CDP is a new claim source and genuinely useful in this estate, since it will
  see things LLDP does not. Needs parsers in fabric-weft and captures. A Cisco
  switch, unlike a firewall, **does** extend the map, so this is the platform
  that most improves coverage.
- **Junos.** It is written and has never met a device (0031). The inventory will
  name the Junos boxes, which means for the first time there is a list of them
  to point a run at. 0031 names exactly what the first real session must
  confirm - driver, `set cli screen-length 0`, the column shapes, the model
  string. That is a short, high-value piece of work and it should happen before
  Cisco, because the code is already there and currently unproven.

---

## 10. Risks, in the order they will actually bite

1. **The inventory is stale and netmapper's plans inherit it.** Mitigated by §5
   and by nothing else. If the coverage and disagreement findings are not built,
   this plan makes a stale file authoritative and prints it nightly on a
   webserver. Do not ship zones without the reporting.
2. **Layout churn at nightly cadence.** Deterministic layout (0019) is what
   makes two plans diffable, but one new access switch can re-wrap a tier (0038,
   0041) and move the whole picture. Nobody noticed at audit cadence. Nightly,
   someone will report it as a bug. Layout stability under small membership
   changes is real work, and it is not in this plan - it should be a decision
   taken knowingly, now, rather than a surprise.
3. **Served plans are an exposure change** (§7). Not engineering, and not
   optional.
4. **PyYAML in the bundle** (§4). Fine on the jump host with the mirror, a dead
   end on a host without it. The unpacker must say so clearly.
5. **Scope creep into monitoring.** The moment there is a web page, people will
   want red/green, history and alerting. This is not an NMS, there is monitoring
   already, and the line should be stated in the record before the first request
   arrives.
6. **Thread 3 is not startable here.** Check Point needs captures from the
   firewall owner and a decision in fabric-weft. Threads 1 and 2 are not blocked
   by it and should not wait for it.

---

## 11. Order of work

Phases 0, 1 and 2 are useful immediately, manually, with no server, no cron and
no service account. That is where to start regardless of how the credential and
capture questions go.

| | Phase | Blocked on |
|---|---|---|
| 1 | **0** - run identity | nothing |
| 2 | **1** - inventory reader | Q1 (the schema) |
| 3 | **2** - zones + inventory reporting | phase 1 |
| 4 | **3** - scheduled runs | service account, vault, SOC window |
| 5 | **4** - retention + index | phase 0, phase 3 |
| 6 | **5** - Check Point | captures, fabric-weft paging decision |
| 7 | **6** - Junos verification, then Cisco | a reachable box; captures |

In parallel, and not optional: the superseding records for 0014 and 0021 before
their phases land, not after.

---

## 12. Questions

Ordered by how much is riding on them. The first one blocks real work.

**Q1 - The YAML schema, and one real file.** I cannot write the reader against
a shape I have not seen. What I need: one real file per distinct shape
(anonymised is fine), the exact key that carries the zone, and whether the shape
is the same across all the repositories or whether each has its own. If the
shapes differ, say how many there are - that is the difference between one
reader and a reader per source.

**Q2 - Which repositories, and where are they on the jump host?** Paths, and
who keeps them up to date. Also: is a device ever in two of them, and if so
which wins?

**Q3 - What is the zone vocabulary?** The actual list of zone names, and whether
a device's zone is a single value or can be a list. Also whether "zone" is the
only axis the team wants plans along, or whether there is a second one in the
YAML already worth supporting (tenant, customer, stage).

**Q4 - A device in two zones: draw it on both plans, or is that an error in the
inventory?** Drawing it on both is my assumption, since element ids stay stable
and drawio diffing still works. Confirm.

**Q5 - Check Point: ClusterXL and VSX.** Does the estate run clusters, and does
it run VSX or virtual systems? VSX changes the model rather than adding a
platform, so this one decides whether phase 5 is medium or large.

**Q6 - Firewall credentials.** Does the service account reach the firewalls at
all, or is that a separate account with separate approval? If separate, netmapper
needs more than one credential per run, which it has never had and which is a
design change worth knowing about early.

**Q7 - Inventory roots and hop distance.** An inventory-supplied root that
nothing reported: dial it anyway at distance 0, or leave it unplaced and refuse
it the way `_unplaced_gate` refuses an unreachable fabric member? My inclination
is to dial it - it was explicitly listed, which is stronger evidence than a hop
count - and to mark it on the plan as reached from the inventory rather than
from the network. Confirm, because it affects what `--depth` means.

**Q8 - fabric-weft: who makes the paging decision?** Gaia needs
`set clienv rows 0`, and both read-only guards will refuse it today. This is a
change and a decision record in fabric-weft, and QUESTIONS.md #1 still does not
say which repository is canonical or who may push to it. Check Point is blocked
on this.

**Q9 - Check Point captures.** From the firewall owner, per command, full tables.
Which commands depends on Q5, but at minimum: version, interfaces, routes, and
whatever Gaia's own asset/hardware command is. Anonymised is fine; what matters
is the header, the footer, the column layout, and one row of every kind the
table can produce.

**Q10 - The SOC window and the schedule.** Still open from QUESTIONS.md #2, and
now it matters: what hour, how often, and does the SOC need telling in advance
that a service account will open 200 sessions from one host nightly.

**Q11 - Access control on the served directory** (§7). Who decides, and is
there an existing internal pattern to follow.
