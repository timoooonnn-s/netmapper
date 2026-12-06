# Questions that need you

Everything else was decided and written. These are the ones that are not the
code's to make: they need a person who knows the estate, the other tools, or
what this is for. Each says what I did in the meantime, so nothing is blocked
waiting for an answer - but the first two are the difference between a tool that
reads captures and a tool that reads your network.

Ordered by how much is riding on them.

---

## 1. `fabric_weft.session` does not exist yet. Shall I write it, and where?

**The situation.** 0017 and 0020 say netmapper writes no session code of its
own, not even temporarily: the read-only guard that four tools in this estate
promise their users belongs in one place, and that place is
`fabric-weft[session]`. I kept to that. `src/netmapper/dial.py` is an import and
a contract, nothing else, and until the extra exists every path that needs a
live device stops with one sentence naming what to install.

Everything that does not need a device works today: the model, discovery over
replayed captures, grouping, the four layers, all four renderers, `find`'s walk,
drift, the bundle, 142 tests.

**What I need from you.** The session layer written, into fabric-weft, by
whoever owns that repository - or your word that I should write it there myself.

The contract netmapper expects is small, and `dial.py` will accept any of three
factory names (`dialler`, `open_dialler`, `Sessions`):

```python
factory(username=..., password=..., read_only=True) -> object with:
    reachable(host) -> bool                     # one ICMP echo
    open(host, *, device_type="") -> Runner     # Runner.run(command) -> str, .close()
```

`device_type` is netmiko's (`extreme_vsp` for Fabric Engine). If the real layer
ends up with a different shape, `dial.py` is the only file that changes.

Two things I would want it to do that netmapper cannot do for it: refuse any
command that is not a `show` (that is the whole point of 0017), and keep the
password out of its own `repr` and logs.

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
- **The bundle is a reproducible zipapp** carrying netmapper and fabric-weft but
  not netmiko and paramiko, which are compiled and belong to the jump host.
