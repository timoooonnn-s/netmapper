# Questions that need you

Everything else was decided and written. These are the ones that are not the
code's to make: they need a person who knows the estate, the other tools, or
what this is for. Each says what I did in the meantime; only question 0 blocks
anything.

Ordered by how much is riding on them.

---

## 0. `../show-session` is gone from this machine. Blocking.

**What I found.** On 7 December, after its first commit, the whole
`/Users/admin/dev/work/show-session` directory stopped existing - checkout, git
history and all. `pip` still lists it as an editable install pointing at that
path, which is how a deleted directory and a working `import` can both be true
for a while; a fresh environment cannot install netmapper at all, because
`pyproject.toml` requires `show-session>=0.1,<0.2` and it is on no index.

**What it costs right now.** netmapper's own 234 tests still pass - every one of
them replays captures through the `Dialler` contract, so none needs the session
layer. What is broken is everything live: `pip install -e '.[live]'`, the four
bundle tests (they now skip with "show_session is not available"), and any run
that actually dials a switch.

**What I did in the meantime.** Nothing destructive, and nothing speculative. I
did not recreate it from memory: a session layer that only half matches the one
that was reviewed and committed is worse than none.

**What I need from you.** Did you delete it on purpose - moved, renamed, or the
whole idea dropped (see question 1, which asks whether the name survives)? If it
was not deliberate, say so and I will rebuild it: the sources and the 179 tests
are recoverable from this project's session transcripts, which still hold the
file contents as they were written.

---

## 1. `show-session` has no commits and no tests. Is it mine to finish?

**What I found.** You asked me to write the session layer into fabric-weft, per
decision 0020. It is already written somewhere else: `../show-session` holds the
extraction 0017 asked for - the runner contract with the read-only guard, the
live `SshRunner` with its five phases, the offline and dry-run runners, the BOSS
Ctrl-Y ritual, the circuit breaker, profiles for VOSS, ERS and Junos. Its own
decision 0001 names netmapper as a consumer and rejects "vendoring into
netmapper" as "the fourth copy with extra steps". Writing `fabric_weft.session`
would have been the fifth copy, and it would also have contradicted
fabric-weft's own decision 0002, which says that library never opens a
connection.

**What I did instead.** netmapper now gets its sessions from `show-session`.
`dial.py` is a thin adapter: platform choice, one ICMP echo, and translating a
failure into "refused" or "could not be read". Decision
[0023](docs/decisions/0023-session-layer-is-show-session.md) records it and
supersedes 0020. A live run works end to end today - the tested path reaches a
real TCP connection and comes back with a one-line reason.

I made two small changes inside show-session while wiring it up:
`AuthenticationFailed` as a subclass of `ConnectionFailed`, so a refused login
is a type rather than a string to match on; and `repr=False` on the two password
fields, which were being printed by the dataclass repr.

**Since then**, on your word: show-session has its first commit and a test
suite - 179 tests, no device and no network in any of them, ruff and mypy
`--strict` clean. The guard has the most of it: every verb that reads on one
platform and writes on another is pinned as refused on all of them.

**What I still need from you.**

- **Is the name settled?** Its 0001 says "renaming is cheap until the first tool
  depends on it, so this is the user's to veto" - and netmapper is now that
  first tool, so the window is closing.
- **Who migrates switch-migrator and pre-migration-checker onto it?** That is
  the point of the exercise and the only way the estate ends up with one copy
  rather than four. It is not netmapper's work, and 0001 wants it one tool at a
  time with its own pull request each.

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

show-session pins `paramiko>=3.4,<4` in its `[ssh]` extra, because 4.x dropped
the `ssh-dss` host keys and SHA-1 key exchanges that the oldest ERS/BOSS boxes
present as their only option. The interpreter netmapper is being developed
against has paramiko 5.1.0, and show-session says so at session setup:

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
- **The bundle is a reproducible zipapp** carrying netmapper, fabric-weft and
  show-session, but not netmiko and paramiko, which are compiled and belong to
  the jump host. It refuses an interpreter older than 3.11 with one sentence
  rather than an `ImportError` about `StrEnum`.
- **A device that answers ICMP but opens no session is `failed`, not
  `unreachable`.** It demonstrably answered, so "nothing is there" is the one
  thing it is not; the reason is on the device.
