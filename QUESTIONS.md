# Questions that need you

Three sections, in this order on purpose:

1. **[What needs you now](#what-needs-you-now)** - the list to act on. Nothing
   in it is blocking the code; each item says what happens meanwhile.
2. **[Answered](#answered)** - settled, kept here so the reasoning is not lost
   and so nothing looks unanswered twice.
3. **[Not questions](#not-questions---things-i-decided-and-you-can-overrule)** -
   things decided without asking, listed so nothing was changed quietly.

**There is a second list, and one question moved to it.** The scheduled-runs,
inventory and firewall work has its own open questions at the top of
[docs/PLAN-inventory-and-scheduling.md](docs/PLAN-inventory-and-scheduling.md),
because they only make sense next to that plan. This file is the existing tool;
that one is the new work.

**"When may a full sweep run, and does the SOC need telling first?"** used to be
question 2 here. It is now **Q1 of that plan**, at your request: it gates the
whole scheduled half of the work, so it belongs with it rather than in a general
list.

---

## What needs you now

Ordered by how much is riding on them.

### 1. Captures, so `find` works below the fabric

**Yours, and on the way** - you said you would take care of these. Kept here
because it is the biggest functional hole in the tool and the work starts the
day they arrive. Nothing is waiting on a decision; this is a spec for what to
send.

`find` takes a MAC or an address and walks the stored plan to the switch the
thing is plugged into. It is the whole answer to "where is this phone", and it
is why the snapshot deliberately keeps no MAC or ARP tables (0022): those go
stale in minutes, so `find` asks the switch live.

It asks three questions, and all three are Fabric Engine's. Landing on a
BOSS/ERS or a Junos box, it now says so and stops rather than sending VOSS
commands to a switch that has never heard of them (0038). Honest - but on a
mixed estate a find dead-ends exactly at the access layer, which is where the
thing you are looking for is plugged in.

**What would fix it**, from one real switch each:

| family | commands |
|---|---|
| **BOSS / ERS** (matters most - it is the access layer) | `show mac-address-table`, `show arp-table`, `show vlan interface info` |
| **Junos** | `show ethernet-switching table`, `show arp`, `show interfaces descriptions` |

Full tables, not trimmed ones: what breaks a table parser is the second page
header, the continuation line and the "Total entries" footer, none of which
appear in a five-row sample. Anonymised is fine and no real MACs are needed -
what is needed is the column layout, the header, the footer, and one row of each
kind the table can produce (learned, static, on a trunk, on an MLT or LAG).

**What I will not do without them.** I could write both from vendor
documentation, as BOSS and Junos discovery was written (0031), labelled
doc-derived under 0010. For `find` that is not good enough: discovery is a
drawing you can sanity-check, while `find` is an answer somebody acts on - they
walk to a rack and unplug a port. A doc-derived column offset that is wrong by
one gives a confident wrong port number, and nothing in the output would say so.

### 2. The firewall and load balancer name patterns are the ones you were unsure of

```
switches      ??-??-s00-??*
routers       ??-??-j00-??*   ??-??-c00-??*
firewalls     fw-???-???*      (not 100% sure)
loadbalancers adc-???-???*     (not 100% sure)
```

They are in `netmapper.toml.example` exactly as written and are a config edit
away from being right, which is the whole point of 0034 - so this blocks
nothing. Two things would make them worth trusting:

- **Check them against a real list of firewall and ADC names.** Too narrow costs
  you a grey box on the plan; too broad labels something a firewall that is not.
  Both are visible - the class is drawn with a `?` and `netmapper show` names the
  pattern that matched - so the first plan is where you check.
- **Tell me if four classes is not enough.** `[roles]` has switch, router,
  firewall, loadbalancer. Wireless controllers, WAN routers or server-facing
  leaves as their own class is a line in `names.ROLE_WORDS` plus a colour, not a
  redesign. I did not invent classes nobody asked for.

Note that `[dial] only` ships set to **switches only**, so every other class is
drawn and never logged in to until you widen it. That changes when Check Point
lands - see the plan.

### 3. One `show isis adjacencies`, from a switch where the uptime parse failed

I fixed what the error message implied (`7d 15:39:06`, and an interface with a
space in its name) and the fix is tested against both - but I inferred the row's
shape from a quoted error rather than from a capture, and I would rather be
sure.

### 4. The Junos commands have never run against a real box

`show version`, `show interfaces terse` and `show lldp neighbors`, read off
vendor documentation (0031). If somebody who runs Junos says those are wrong or
thin, the fix is two lines in `commands.toml` on the day they say so, and no
release of this tool.

The same file exists for **the ERS firmware spread**:
`[boss.release."v6*"]` and friends are there for the case where the switch in
the next cabinet does not take the same words. Whether this estate needs one,
only a run against the older stacks will say.

### 5. Does anybody actually look for a MAC on a non-fabric switch?

`netmapper find` sends Fabric Engine commands to whatever device the fabric
pointed it at. On an ERS or a Junos box those are refused, which lands as a note
on the answer rather than anything worse. Making it ask each platform its own
question is a change to `locate`, and it wants your word on whether finding a
MAC on a non-fabric switch is something you do.

**One thing I would decide differently if you disagree:** `find` could fall back
to reading the *fabric* for the MAC and reporting the nearest fabric switch plus
"it is somewhere behind this access switch, which I cannot read". That is a real
partial answer and it would work today on your estate. Say the word and I will
build it; I left it out because a partial answer that looks like a full one is
the failure mode I trust least.

---

## Answered

Kept so the reasoning survives, and so nothing reads as open twice.

### The session layer lives in fabric-weft, and fabric-weft is yours

Extracted from switch-migrator's `connection.py` rather than written out again,
and on that repository's `main` - you merged PR #3 yourself. netmapper points at
it (0024), depends on one library instead of two, and the live path is verified
end to end.

**Who owns it, answered.** You manage all of them. **GitHub is canonical**; the
company GitLab exists but this machine will never reach it, and a merge back from
it is possible in principle and not expected in practice. Everything that uses
fabric-weft is your own project.

Two consequences worth writing down:

- **The Gaia session change has a clear owner.** Check Point needs a profile in
  fabric-weft, including a paging command both read-only guards currently refuse
  (see the plan's §6). That was listed as blocked on "who decides and who may
  push". It is not blocked: it is yours. What is left is making the change.
- **The consolidation argument has little left to do.** fabric-weft's 0028 wanted
  pre-migration-checker and TRuffle migrated onto the shared layer, one at a time.
  pre-migration-checker is de facto dead, and TRuffle is a device manager rather
  than a switch manager, so whether it is worth migrating is a judgement call
  rather than a debt. The "one copy of the SSH layer rather than four" goal is
  effectively met at two, and that is fine.

### BOSS and Junos are written, and are on `main`

They were on the `boss-and-junos` branch waiting for fabric-weft's PR ahead of
them. That landed: `platforms/boss.py` and `platforms/junos.py` ship, with BOSS
on real work captures and Junos on vendor documentation, each labelled with the
evidence behind it (0031). How far to trust each is a table in the README.

### Pacing, and who a run logs in as

You said you would let it run under your user. So concurrency defaults to 4
rather than 10-20, a run can be paced deliberately, and every run records who
ran it and when (0021). The second half of that record - that there is no
unattended run - is what the new plan supersedes, deliberately and with a
service account and a vault behind it.

### The first run in your estate said more about the tool than the network

Three things were wrong and are fixed (0036, 0037, 0038): `--depth 3` was doing
nothing, because the crawl stops at whichever of `--depth` and `--expand-hops`
is tighter and the bounds line now names which; `--depth 1` read two hundred
switches because fabric members were filed as one hop out for having been named
in the roster, and `--depth` now binds the fabric; and the plan drew two hundred
groups of one box, because any host name without a site prefix was taken to be
its own site. Start a run with `--dry-run` now: one login, and it prints what it
would do next.

### Firewalls and load balancers have no commands at all

Because they have no parser, and a command whose output nobody reads is a round
trip for nothing. They are on the plan as classified nodes and are never
dialled. **This is what the new plan changes**, Check Point first.

### `run.json` stays private

You said everything is meant to be read by people for now, so the snapshot's
shape stays netmapper's own business and I change it freely. The day something
else reads it, it becomes an interface and that is a decision record. (Phase 1 of
the new plan changed it again - schema 5 - under exactly that freedom.)

### The documentation is in three parts, at your word

`README.md` is first glance, `docs/REFERENCE.md` is every command, flag, config
key, output file and finding in detail, `docs/DEVELOPMENT.md` is how to work on
it. `DESIGN.md` stays the shape of the whole thing in one page.

### The route detail is a flag, and the snapshot stays readable

You would rather keep the small snapshot (1.2 MB at estate size) with a verbose
mode that says plainly what it costs. That is 0026 and 0027: `--with-routes`
keeps every prefix and lets the VRF rule name the ones a peer is missing, `plan`
warns before such a run and prints the file size afterwards, and no extra
commands are sent either way. The default snapshot stays indented and readable
at your word, even though compacting would take 1.24 MB to 0.66 MB; only the
verbose form is written compact, where the same indenting costs 30 MB.

---

## Not questions - things I decided and you can overrule

Small, and listed only so nothing was changed quietly.

- **Per-site output stays an extra, not the default.** Your words: an overview by
  default, with the choice of a site split when you need one. `--per-site` adds
  the per-site sets and nothing was removed.
- **`find` resolves a host name through DNS** (0029), on by default, because what
  people actually have is a name - a ticket says "pc-4711 cannot print". The
  answer says what it resolved to, and a name DNS does not know says that plainly
  instead of "not a MAC or an address". `--no-dns` turns it off. This is still the
  only lookup netmapper makes outside the devices themselves.
- **A run is bounded, and says so before it starts** (0028). The session cap is
  **200**, not 500 - your "way too much" was right. The LLDP walk past the seed
  stops at **2 hops** by default, while the fabric itself is never cut by that,
  because one login names every member. `--depth` still caps everything when you
  ask it to. **It cannot loop**: every device is interned once and only an unread
  one is ever dialled, so a cycle in the network is a cycle in the drawing and not
  in the crawl.
- **A box is dialled as what it probably is** (0032). Each platform carries its own
  probe, the profile a session opens with comes from what is already free - a
  platform already established, else a neighbour's LLDP system description, else
  Fabric Engine - and never from a host name. Only a box whose family we guessed
  wrong costs a second login: exactly one, against the same session budget.
- **Old ERS gear: the pin belongs to the host, not to netmapper** (0030). paramiko
  5.1 has *removed* the SHA-1 key exchanges and both legacy host-key types, and a
  library cannot be talked into offering what it has deleted. So netmapper adds no
  pin and one sentence: a negotiation failure names the cause and says
  `paramiko>=3.4,<4`, but only when the installed paramiko has actually lost the
  algorithms.
- **The bundle is one self-extracting text file that rebuilds the repository**
  (0033), at your word, the same shape as TRuffle's and fabric-weft's. **Nothing
  of fabric-weft's is in it**, also at your word: it is a separate repository with
  a bundle of its own, and a copy here would be a second truth about which parsers
  a host is running. So a complete install on a bare host is two bundles, and
  netmapper's unpacker says which of the two the host is in.
- **`rich` is not used for terminal output**, although 0018 permits it. The output
  gets pasted into tickets and read over remote sessions on Windows jump hosts,
  and ANSI and box-drawing characters go wrong in both.
- **A run id takes a `-2` suffix** when a second run lands in the same second,
  instead of overwriting the first - the first is what drift compares against.
- **Parallel links are drawn fanned out**, 15px apart, in all three renderers, so
  a two-member MLT looks like two cables.
- **A device that answers ICMP but opens no session is `failed`, not
  `unreachable`.** It demonstrably answered, so "nothing is there" is the one thing
  it is not; the reason is on the device.
- **Decision 0022 was cited by the code but never written.** It is written now: ARP
  and FDB are not in the snapshot, because a stored MAC table answers confidently
  and wrongly, and `find` reads them live instead. This narrows 0007.
