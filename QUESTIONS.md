# Questions that need you

Everything else was decided and written. These are the ones that are not the
code's to make: they need a person who knows the estate, the other tools, or
what this is for. Each says what I did in the meantime, so nothing is blocked
waiting for an answer.

Ordered by how much is riding on them.

---

## 1. fabric-weft: which repository is canonical, and who migrates onto it

**Settled.** The session layer lives in fabric-weft as `fabric_weft.session`,
extracted from switch-migrator's `connection.py` rather than written out again,
and it is on that repository's `main` - you merged PR #3 yourself. netmapper
points at it (0024), depends on one library instead of two, and the live path
is verified end to end.

**What I still need.**

- **Which repository is the real fabric-weft.** You said it runs in a separate
  GitLab in the company; this machine's checkout has only your GitHub. If
  GitLab is canonical and GitHub is a mirror, that belongs in fabric-weft's
  README, because the next person to extract something into it will push to
  whichever remote they found first. Give me the URL and I will add the remote;
  the push there, with whatever VPN and credentials it needs, is yours.
- **Who migrates pre-migration-checker and TRuffle.** That is the point of the
  exercise and the only way the estate ends up with one copy of the SSH layer
  rather than four. switch-migrator is yours. The other two are unassigned, and
  fabric-weft's 0028 wants them one at a time with a pull request each. They can
  start now: the layer is on `main`.

## 2. Is there an hour when a full sweep is unwelcome?

This is the half of the old pacing question your answer did not cover, and it is
the half only you can answer. The run is now bounded at 200 sessions, four at a
time, stopping two hops past the seed (0028) - so a free run is minutes, not an
afternoon, and it says so before it starts.

What I still do not know is what your monitoring alerts on, and whether a full
read of the estate is a thing to do at nine in the morning or out of hours. If
there is a window or a rate your SOC would rather see, tell me and it becomes
the default in `netmapper.toml.example` rather than something each person has to
remember. Until then the defaults are gentle and nothing is scheduled: netmapper
runs as a person, under their own credentials, never as a service account (0021).

---

## 3. The firewall and load balancer patterns are the ones you were unsure of

You gave four naming patterns and said the last two were the shaky ones:

```
switches      ??-??-s00-??*
routers       ??-??-j00-??*   ??-??-c00-??*
firewalls     fw-???-???*      (not 100% sure)
loadbalancers adc-???-???*     (not 100% sure)
```

They are in `netmapper.toml.example` exactly as written, and they are a config
edit away from being right - which is the whole point of 0034, so this is not
blocking anything. Two things would make them worth trusting:

- **Check them against a real list of firewall and ADC names.** A pattern that
  is too narrow costs you a grey box on the plan; one that is too broad labels
  something as a firewall that is not. Both are visible - the class is drawn
  with a `?` and `netmapper show` names the pattern that matched - so you can
  check the first plan and fix the file.
- **Tell me if four classes is not enough.** `[roles]` has switch, router,
  firewall, loadbalancer. If this estate needs wireless controllers, WAN routers
  or server-facing leaves as their own class on the plan, that is a line in
  `names.ROLE_WORDS` plus a colour, not a redesign. I did not invent classes
  nobody asked for.

`[dial] only` ships set to **switches only**, because that is where you said
your own knowledge is best. Every other class is on the plan and never logged
in to until you widen it.

## 4. The commands are now a file, and two of them want somebody who knows

`commands.toml` overrides any command netmapper sends, per platform and per
software release, and `netmapper commands` prints the whole catalogue as that
file (0035). Nothing is blocked - the shipped defaults are what they always
were - but this is the file that exists for knowledge that is not mine:

- **The Junos commands have still never run against a real box.** They are
  `show version`, `show interfaces terse` and `show lldp neighbors`, read off
  vendor documentation (0031). If somebody who runs Junos tells you those are
  wrong or thin, the fix is two lines in `commands.toml` on the day they say so,
  and no release of this tool.
- **The ERS firmware spread.** `[boss.release."v6*"]` and friends exist for
  exactly the case where the switch in the next cabinet does not take the same
  words. Whether this estate actually needs one, only a run against the older
  stacks will say.
- **Firewalls and load balancers have no commands at all yet**, because they
  have no parser - and a command whose output nobody reads is a round trip for
  nothing. They are on the plan as classified nodes (question 3) and are never
  dialled. Adding one for real is a parser in fabric-weft plus a platform module
  here; the commands half is then a file, which is the point of 0035.

**One gap I found and did not close.** `netmapper find` sends Fabric Engine
commands - `show ip arp`, `show vlan mac-address-entry`, `show i-sid
mac-address-entry` - to whatever device the fabric pointed it at, whatever
platform that device turned out to be. On an ERS or a Junos box those are
refused, which lands as a note on the answer rather than anything worse, so
`find` still works and says where it looked. Making it ask each platform its own
question is a change to `locate`, not to this, and it wants your word on whether
finding a MAC on a non-fabric switch is something you actually do.

## 5. The first run in your estate said more about the tool than the network

Answered in code, listed here because it is worth knowing what changed about a
tool you have already run once (0036, 0037, 0038):

- `--depth 3` was doing nothing. The crawl stops at whichever of `--depth` and
  `--expand-hops` is tighter; with the default `--expand-hops 2`, a `--depth` of
  2 or more changed nothing at all. The bounds line now names the binding limit.
- `--depth 1` read two hundred switches because fabric members were filed as
  one hop out for having been named in the roster. `--depth` now binds the
  fabric; a member at unknown distance is drawn, not dialled.
- The plan drew two hundred groups of one box, because any host name without a
  site prefix in it was taken to be its own site. Start a run with
  `netmapper plan <seed> --dry-run` now: one login, and it prints what it would
  do next.

**What I would still like from you:** the output of `show isis adjacencies`
from one of the switches where the uptime parse failed. I fixed what the error
message implied (`7d 15:39:06`, and an interface with a space in its name), and
the fix is tested against both - but I inferred the row's shape from a quoted
error rather than from a capture, and I would rather be sure.

## In flight

- **BOSS/ERS and Junos are written** (0031), from the captures in your other
  repositories and from vendor documentation, under 0010's rule that
  doc-derived output is labelled as such. They are on the `boss-and-junos`
  branch, not on `main`, waiting on fabric-weft's PR ahead of them.
  `--fabric-engine-only` still gives you a run that touches only the family we
  are sure of (0028).

---

## Not questions - things I decided and you can overrule

Small, and listed only so nothing was changed quietly.

- **Per-site output stays an extra, not the default.** Your words: an overview
  by default, with the choice of a site split when you need one. That is what
  `plan` does; `--per-site` adds the per-site sets and nothing was removed.
- **`find` resolves a host name through DNS** (0029), on by default, because
  what people actually have is a name - a ticket says "pc-4711 cannot print".
  The answer says what it resolved to, and a name DNS does not know says that
  plainly instead of "not a MAC or an address". `--no-dns` turns it off. This is
  still the only lookup netmapper makes outside the devices themselves.
- **A run is bounded, and says so before it starts** (0028). The session cap is
  **200**, not 500 - your "way too much" was right, and 200 leaves room for an
  estate that grew rather than a crawl that got loose. The LLDP walk past the
  seed now stops at **2 hops** by default (`--expand-hops`), while the fabric
  itself is never cut by that, because one login names every member and reading
  them all is bounded whatever the diameter. `--depth` still caps everything
  when you ask it to. And `plan` prints its bounds before the first session,
  then a line per wave, so a long sweep is never silent.
  **It cannot loop**: every device is interned once and only an unread one is
  ever dialled, so a cycle in the network is a cycle in the drawing and not in
  the crawl. That was already true - it was just nowhere anybody could see it.
- **A box is now dialled as what it probably is** (0032). 0031 left one thing
  open that I have since closed: every session used to open with the Fabric
  Engine profile, so an ERS or a Junos box was recognised but never actually
  read. Now each platform carries its own probe (`show sys-info` for Fabric
  Engine and BOSS, `show version` for Junos), the profile a session opens with
  comes from what is already free - a platform already established, else the
  system description a neighbour gave over LLDP, else Fabric Engine - and the
  other families' probes are asked in the session that is already open. Only a
  box whose family we guessed wrong costs a second login: exactly one, counted
  against the same 200-session budget, and a run with no room left says so
  rather than quietly overrunning. Never guessed from a host name - a naming
  convention is somebody's habit, not evidence. `--fabric-engine-only` is
  unchanged and still opens Fabric Engine sessions and nothing else.
- **Old ERS gear: the pin belongs to the host, not to netmapper** (0030). I read
  what switch-migrator does - it appends the SHA-1 key exchanges, CBC ciphers
  and `ssh-rsa`/`ssh-dss` host keys to the *end* of paramiko's preference lists,
  so modern gear is unaffected - and that code came across with the session
  layer, so netmapper already inherits it. But measured on this machine,
  paramiko 5.1 has **removed** all three SHA-1 key exchanges and both legacy
  host-key types; only the CBC ciphers are left. A library cannot be talked into
  offering what it has deleted. So netmapper adds no pin and one sentence: a
  negotiation failure now names the cause and says `paramiko>=3.4,<4` - but only
  when the installed paramiko has actually lost the algorithms. A jump host that
  must reach old ERS installs that paramiko; one that only talks to Fabric
  Engine does not care.
- **`run.json` stays private, and the idea is parked.** You said everything is
  meant to be read by people for now, so I keep treating the snapshot's shape as
  netmapper's own business and change it freely. The day something else reads
  it, it becomes an interface and that is a decision record.
- **The documentation is in three parts at your word.** `README.md` is first
  glance - what it is, how to install it, the five commands, the flags worth
  knowing - `docs/REFERENCE.md` is every command, flag, config key, output file
  and finding in detail, and `docs/DEVELOPMENT.md` is how to work on it: the
  checks, the fixtures, how to add a rule or a platform, and the invariants not
  to break. `DESIGN.md` stays what it was, the shape of the whole thing in one
  page.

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
- **The bundle is one self-extracting text file that rebuilds this repository**
  (0033), at your word: the same shape as TRuffle's and fabric-weft's, because a
  delivery nobody runs the way the others are run is a delivery that does not
  work. Move the file to the server, run it there, and the tree is on disk;
  `./netmapper plan <seed>` runs it with nothing installed, and a newer bundle
  run in the same folder updates that copy, removing only files a bundle
  installed. The zipapp is gone. **Nothing of fabric-weft's is in it**, also at
  your word - it is a separate repository with a bundle of its own, and a copy
  in here would be a second truth about which parsers a host is running. So a
  complete install on a bare host is two bundles; netmapper's unpacker looks for
  the other one and says whether it found it, with the path it expects. netmiko
  and paramiko are the jump host's own, as before. An interpreter older than
  3.11 still gets one sentence rather than an `ImportError` about `StrEnum` -
  now from `./netmapper`, which is the file such a Python can still parse.
- **A device that answers ICMP but opens no session is `failed`, not
  `unreachable`.** It demonstrably answered, so "nothing is there" is the one
  thing it is not; the reason is on the device.
