# Questions that need you

Everything else was decided and written. These are the ones that are not the
code's to make: they need a person who knows the estate, the other tools, or
what this is for. Each says what I did in the meantime, so nothing is blocked
waiting for an answer.

Ordered by how much is riding on them.

---

## 1. The session layer is on fabric-weft's `main`, locally. It needs pushing.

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

**Where it is now.** You said to put it in the repository, so it is: merged
into `main` in `../fabric-engine-parser` with a merge commit that says what
landed and why, 1405 tests, ruff and mypy clean on `main` afterwards, and
netmapper's own 287 still passing against it. `main` is **three commits ahead
of `origin/main` and nothing is pushed**.

**What I need from you.**

- **The push, and where to.** This checkout has one remote, your GitHub
  (`origin` and `fabric-engine-parser`, same URL), and the company GitLab you
  named is not configured here - I have no URL for it and would not add a
  remote or push to a company server on my own. Say the word and I will push
  `main` to GitHub, which also closes
  [PR #3](https://github.com/timoooonnn-s/fabric-engine-parser/pull/3); give me
  the GitLab URL and I will add the remote, but the push there, with whatever
  it needs in the way of VPN and credentials, is yours.
- **Which repository is canonical.** If GitLab is the real fabric-weft and
  GitHub is a mirror, that is worth a line in fabric-weft's README, because the
  next person to extract something into it will push it to whichever one they
  found first.
- **Who migrates switch-migrator, pre-migration-checker and TRuffle onto it?**
  That is the point of the exercise and the only way the estate ends up with
  one copy rather than four. You said switch-migrator is yours. The other two
  are still unassigned, and fabric-weft's 0028 wants them one at a time with a
  pull request each. They can start now: the layer is on `main`.

## 2. Is per-site output still what you want, now that you can see one?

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

## 3. Should `find` resolve a host name through DNS?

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

## 4. BOSS/ERS and Junos: whose captures, and when?

0011 says these wait on fabric-weft parsers, and 0010 forbids writing a command
mapping with no real output behind it. I wrote neither platform. They are not
hard once the input exists - `platforms/fabric_engine.py` is the template, and
`platforms/__init__.py` takes a new one in one line.

What I need is a capture set per platform, from real boxes in this estate:
identity, interfaces, LLDP neighbours, and routes. Everything after that is
mechanical. If BOSS matters more than it looks, say so and I will push the
parsers into fabric-weft first.

## 5. How much of the estate may a run touch, and when?

0021 says netmapper runs as a person, four sessions at a time, pacing available,
never scheduled - and 150 logins from one host in a minute is what a sweep looks
like to anyone watching. The defaults are deliberately gentle: `workers = 4`,
`pace = 0.0`, `max_sessions = 500` as a runaway guard.

I do not know what your monitoring actually alerts on, or whether a full read of
the estate is a thing to do in the morning or out of hours. If there is a limit
or a window, tell me and it becomes the default in `netmapper.toml.example`
rather than something each person remembers.

## 6. Does anything else in the estate want the plan as data?

Every artifact today is for a person: HTML to read, drawio to edit, SVG to
print, a terminal summary to paste into a ticket. `run.json` is the snapshot,
and its shape is netmapper's own business - I have been changing it freely.

If something else is going to read it - a dashboard, a CMDB import, another
script - say so, because then it is an interface and stops being free to change.
Until you say so I will keep treating it as private.

## 7. Old ERS gear needs paramiko 3.x. This machine has 5.1.

fabric-weft pins `paramiko>=3.4,<4` in its `[session]` extra, because 4.x
dropped the `ssh-dss` host keys and SHA-1 key exchanges that the oldest ERS/BOSS
boxes present as their only option. The interpreter netmapper is being developed
against has paramiko 5.1.0, and the session layer says so at session setup:

    this paramiko build does not implement ssh-rsa, ssh-dss,
    diffie-hellman-group14-sha1 ... very old ERS gear may still refuse to connect

For Fabric Engine it changes nothing. It decides whether netmapper can reach a
BOSS stackable at all, the day BOSS support arrives (question 4). If those boxes
matter, the jump host needs the pinned paramiko - and if they do not, the pin
can go and the estate can move on. I do not know which, and it is not a thing to
guess on the day somebody needs the plan.

---

## Not questions - things I decided and you can overrule

Small, and listed only so nothing was changed quietly.

- **The last fabric rule is written, and the route detail is a flag.** You said
  you would rather keep the small snapshot (1.2 MB at estate size), with a
  verbose mode that says
  plainly what it costs. That is 0026 and 0027: `vrf_peers_disagree` compares
  the per-VRF summary by default, `--with-routes` keeps every prefix and lets
  the same rule name the ones a peer is missing, and the measured table is in
  the README next to the flag. `plan` also warns on stderr before such a run
  and prints the file's size afterwards. No extra commands either way - the
  tables were already being read and discarded. The default snapshot stays
  **indented and readable** at your word, even though compacting it would take
  1.24 MB to 0.66 MB: it is a file people open, and half a megabyte is not
  worth making it unreadable. Only the verbose form is written compact, where
  the same indenting costs 30 MB.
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
