# Questions that need you

Everything else was decided and written. These are the ones that are not the
code's to make: they need a person who knows the estate, the other tools, or
what this is for. Each says what I did in the meantime, so nothing is blocked
waiting for an answer.

Ordered by how much is riding on them.

---

## 1. The session layer moved to fabric-weft. PR #3 needs merging.

**Settled, and not by me.** `show-session` is gone - checkout, git history and
all - and its replacement is better: the session layer now lives in fabric-weft
as `fabric_weft.session`, extracted from switch-migrator's `connection.py`
rather than written out again, and fabric-weft amended its own decision 0002
(no connections, no dependencies) head-on to take it. netmiko and paramiko are
its `[session]` extra, so `pip install fabric-weft` still installs nothing and
the parsers still import with nothing.

**What I did.** netmapper points at the new address.
[0024](docs/decisions/0024-session-layer-is-fabric-weft-session.md) records it
and supersedes 0023. `dial.py` did not change shape - it was written as an
adapter against a name, and both sides are the same extraction, so the names
all matched. netmapper now depends on **one** library instead of two, the
bundle carries one instead of two, and I verified the live path end to end:
a real TCP attempt, `DialFailed` with a one-line reason, and the same from the
zipapp. I did not rebuild `show-session`: two copies of one layer is the thing
0017 exists to prevent.

**What I need from you.**

- **Merge [PR #3](https://github.com/timoooonnn-s/fabric-engine-parser/pull/3)
  on fabric-engine-parser.** Until it does, `fabric_weft.session` exists only on
  the `session-layer` branch. Anyone on `main` gets a netmapper that parses and
  renders perfectly and cannot dial anything - with one sentence saying so,
  which is the designed failure, but still a failure.
- **Who migrates switch-migrator, pre-migration-checker and TRuffle onto it?**
  That is the point of the exercise and the only way the estate ends up with
  one copy rather than four. You said switch-migrator is yours. The other two
  are still unassigned, and fabric-weft's 0028 wants them one at a time with a
  pull request each.

## 2. The last fabric rule: how much route detail may the snapshot carry?

**What it is.** DESIGN section 7's last unwritten finding - a VRF whose routes
point where its peers' do not. `rules.NOT_YET` has named it since the rebuild.

**The collection is already paid for.** `_routing` runs `show ip route` and then
`show ip route vrf <name>` for every VRF on every device, parses all of it, uses
it for the VRF summaries and the next-hop claims, and throws the records away -
the same shape the I-SID gap had (0025). No new command, no new session, no
extra second on a run. The only question is what the snapshot keeps.

**What each answer costs.** Measured on this machine, for the 168-device estate
of 0012 at two VRFs a device. The snapshot today is **0.70 MB**:

| kept per VRF per device | 200 prefixes | 1 000 | 5 000 |
|---|---|---|---|
| the full record (11 fields) | 13.8 MB | 69.1 MB | 345.4 MB |
| prefix, next hop, protocol | 4.8 MB | 23.9 MB | 119.5 MB |
| prefix and next hop | 2.1 MB | 10.4 MB | 52.2 MB |
| the prefix set alone | 1.2 MB | 5.9 MB | 29.8 MB |
| a count and a SHA-256 | 36 KiB | 36 KiB | 36 KiB |

Comparing them is free either way: forty nodes of five thousand prefixes is
103 ms. Holding them all in memory to compare at the end of a run is not - 28 MB
at a thousand prefixes, 257 MB at five thousand.

**What I think, and why.** 0019 says every artifact is one self-contained file
somebody copies to a notebook and mails on. A 24 MB `run.json` is not that, and
a 69 MB one is a different tool with a different name. There are four tiers:

- **Free.** Say it from what is already stored. `Vrf` carries `prefix_count`,
  `has_default_route` and the next hops, so: a VRF one peer has and another
  does not, a default route some peers have and others do not, a peer whose
  count is an order out, a VRF with a prefix and no next hop. The lab has one
  of these already - fe-03's `blue` has a next hop and fe-04's has none. It
  catches the common faults and names no prefix.
- **+36 KiB.** A count and a digest of the sorted prefix set per VRF. Turns "the
  counts match" into "the routes are identical", and lets `drift` say a VRF's
  routes changed between runs. Still names no prefix.
- **+5.9 MB (8x the plan).** The prefix sets. Now the finding can say *which*
  prefixes a peer is missing. This is the first tier that answers the question
  DESIGN actually asks.
- **+24 MB and up.** Next hops too. This is where the one-file artifact stops
  being one file.

**What I did in the meantime.** Built the free tier, because it needed nothing
from you: `vrf_peers_disagree` is written and in `RULES`, it says the four
things above, and 0026 records why it compares summaries rather than tables.
The lab proves it on real captures - fe-04's `blue` has a prefix and no next
hop. Section 7's list is now fully written, and `rules.NOT_YET` is down to one
degree of detail rather than a missing rule.

**What is still yours to answer** is the detail: whether the snapshot gets the
digest, the prefix sets, or neither. My recommendation is **the digest, and
then the detail the way 0022 already answers this class of question**: not in
the snapshot at all.
ARP and FDB are read live by `find` and never stored, because they are big,
they age, and the answer is wanted about one thing at a time. A `netmapper
routes <vrf>` that dials that VRF's peers, compares their tables in memory and
prints what is missing where is the same shape, costs the snapshot nothing, and
is honest about being a live question rather than a stored fact.

**What I need from you.** Whether to add the digest (+36 KiB, one more check:
"identical counts, different routes", and `drift` can see a VRF's routes
change), and whether a live `netmapper routes <vrf>` is worth building. If you
want the prefix sets in the snapshot after all, say so and 0019's "one file"
promise gets a number next to it rather than being bent quietly.

## 3. Is per-site output still what you want, now that you can see one?

**What I changed.** DESIGN section 1 says a plan is written per site. Rendering
the four-node lab that way produced thirty files, and on a real estate it is a
dozen sites times two formats times four SVG layers - a share folder nobody
opens. The whole plan is also the only artifact where a link *between* two sites
is drawn at all.

So `plan` now writes the whole plan by default, and `--per-site` adds the
per-site sets. Nothing was removed.

**What I need from you.** Whether the per-site set is what you actually carry
into a room, in which case I will make it the default again and put the whole
plan behind a flag instead. You have been in that room; I have not.

## 4. Should `find` resolve a host name through DNS?

**The tension.** DESIGN section 9 says no call that leaves the host, including
vendor lookups - which is why the OUI table is a file in the package. But
`netmapper find printer-3f-07` has to turn that name into an address somehow,
and the only thing that can is the resolver.

**What I did.** `find` resolves host names with `socket.getaddrinfo`, and
`--no-dns` turns that off. A MAC or an IP address never touches the resolver,
and nothing about a *plan* resolves anything. My reading is that the rule is
about data sources - no DCIM, no vendor API, nothing that makes the picture
depend on another system, which is why the vendor table is a file (0005) - and
that asking the resolver what `printer-3f-07` means is the same class of thing
as asking a switch for its ARP table.

**What I need from you.** A yes, or a correction. If the rule is literal, I will
make `--no-dns` the default and `find` will ask you for the address.

## 5. BOSS/ERS and Junos: whose captures, and when?

0011 says these wait on fabric-weft parsers, and 0010 forbids writing a command
mapping with no real output behind it. I wrote neither platform. They are not
hard once the input exists - `platforms/fabric_engine.py` is the template, and
`platforms/__init__.py` takes a new one in one line.

What I need is a capture set per platform, from real boxes in this estate:
identity, interfaces, LLDP neighbours, and routes. Everything after that is
mechanical. If BOSS matters more than it looks, say so and I will push the
parsers into fabric-weft first.

## 6. How much of the estate may a run touch, and when?

0021 says netmapper runs as a person, four sessions at a time, pacing available,
never scheduled - and 150 logins from one host in a minute is what a sweep looks
like to anyone watching. The defaults are deliberately gentle: `workers = 4`,
`pace = 0.0`, `max_sessions = 500` as a runaway guard.

I do not know what your monitoring actually alerts on, or whether a full read of
the estate is a thing to do in the morning or out of hours. If there is a limit
or a window, tell me and it becomes the default in `netmapper.toml.example`
rather than something each person remembers.

## 7. Does anything else in the estate want the plan as data?

Every artifact today is for a person: HTML to read, drawio to edit, SVG to
print, a terminal summary to paste into a ticket. `run.json` is the snapshot,
and its shape is netmapper's own business - I have been changing it freely.

If something else is going to read it - a dashboard, a CMDB import, another
script - say so, because then it is an interface and stops being free to change.
Until you say so I will keep treating it as private.

## 8. Old ERS gear needs paramiko 3.x. This machine has 5.1.

fabric-weft pins `paramiko>=3.4,<4` in its `[session]` extra, because 4.x
dropped the `ssh-dss` host keys and SHA-1 key exchanges that the oldest ERS/BOSS
boxes present as their only option. The interpreter netmapper is being developed
against has paramiko 5.1.0, and the session layer says so at session setup:

    this paramiko build does not implement ssh-rsa, ssh-dss,
    diffie-hellman-group14-sha1 ... very old ERS gear may still refuse to connect

For Fabric Engine it changes nothing. It decides whether netmapper can reach a
BOSS stackable at all, the day BOSS support arrives (question 5). If those boxes
matter, the jump host needs the pinned paramiko - and if they do not, the pin
can go and the estate can move on. I do not know which, and it is not a thing to
guess on the day somebody needs the plan.

---

## Not questions - things I decided and you can overrule

Small, and listed only so nothing was changed quietly.

- **Decision 0022 was cited by the code but never written.** It is written now:
  ARP and FDB are not in the snapshot, because a stored MAC table answers
  confidently and wrongly, and `find` reads them live instead. This narrows
  0007, which said they would still be collected.
- **`rich` is not used for terminal output**, although 0018 permits it. The
  output gets pasted into tickets and read over remote sessions on Windows jump
  hosts, and ANSI and box-drawing characters go wrong in both.
- **A run id now takes a `-2` suffix** when a second run lands in the same
  second, instead of overwriting the first - the first is what drift compares
  against.
- **Parallel links are drawn fanned out**, 15px apart, in all three renderers,
  so a two-member MLT looks like two cables.
- **The bundle is a reproducible zipapp** carrying netmapper and fabric-weft -
  parsers and session layer both - but not netmiko and paramiko, which are
  compiled and belong to the jump host. It refuses an interpreter older than 3.11 with one sentence
  rather than an `ImportError` about `StrEnum`.
- **A device that answers ICMP but opens no session is `failed`, not
  `unreachable`.** It demonstrably answered, so "nothing is there" is the one
  thing it is not; the reason is on the device.
