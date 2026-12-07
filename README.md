# netmapper

A network plan of an Extreme Fabric Engine network, **drawn from the network
itself** - this morning, not two years ago by hand.

You give it one switch. It logs in read-only, learns the whole fabric from that
one session, expands outward over LLDP, and writes a plan you can read, edit,
print and mail.

It takes nothing but a seed and your credentials. No DCIM, no IPAM, no
inventory export: a plan you cannot produce without someone else's export is a
plan you cannot produce on the day you need one.

**Read-only. Only `show` commands, forever.** The guard is in the session
layer, not here - netmapper has no code that could send anything else.

---

## Getting it

From a checkout, with its sibling library beside it -
[fabric-weft](../fabric-engine-parser), which carries both the parsers and the
session layer:

```
pip install -e ../fabric-engine-parser
pip install -e .
```

A live run also needs the SSH stack, which belongs to the session layer:

```
pip install -e '../fabric-engine-parser[session]'
```

Without it everything that needs no device still works - reading a stored run,
drift, re-rendering - and `plan` says in one sentence what to install.

Onto a jump host that cannot install anything - one file, copied over:

```
python3 tools/make-bundle.py          # -> dist/netmapper-<version>.pyz
python3 netmapper.pyz plan gx-11-s72-p1
```

The bundle carries netmapper and fabric-weft, parsers and session layer both. It
does not carry netmiko and paramiko, which are compiled and have to match the
host's Python; the jump host supplies those. Everything that needs no network -
`show`, `drift`, reading a stored run - works from the bundle alone. It needs
Python 3.11 or newer and says so plainly on an older one.

Onto a host you can only reach by mail - a `.pyz` is a zip, and a zip is what a
gateway strips:

```
python3 tools/make-bundle.py --mail   # -> dist/netmapper-bundle-<version>.py
```

That is the same bundle as plain ASCII, with a SHA-256 inside it. On the far
side `python3 netmapper-bundle-<version>.py` checks the checksum, writes
`netmapper.pyz` next to itself and tells you the next command; `--list` shows
what is in it without writing anything, and a file a mail client reflowed is
refused rather than half-installed. The idea is TRuffle's, which solved this
first.

Both forms are built from the contents and nothing else - no build time, no
host name - so two people building from one commit get the same bytes, and "is
this the one we tested?" is a question `cmp` can answer.

## Using it

```
netmapper plan gx-11-s72-p1            # read the network, write a plan
netmapper find 00:1b:4f:12:34:56       # which switch and port is this on
netmapper drift                        # what changed since the last plan
netmapper runs                         # the stored runs
netmapper show gx-11-s72-p1            # one device, and why it is on the plan
```

`plan` writes four things into `plans/<run>/`:

| File | For |
|---|---|
| `plan-all-<stamp>.html` | reading it: four layers, search, zoom and pan, click a node for detail. One file, no CDN, no fetches |
| `plan-all-<stamp>.drawio` | **changing it**: plain XML, free offline editor, stable ids so two plans diff |
| `plan-all-<layer>-<stamp>.svg` (`--svg`) | printing and pasting into a document. Zero script |
| `run.json` | the snapshot. Stays here; `find` and `drift` read it |

Useful flags:

| | |
|---|---|
| `--per-site` | also write one set of files per site |
| `--svg` | also write one SVG per layer |
| `--anonymize` | pseudonyms instead of names, addresses and serials - for a plan that will be mailed on |
| `--depth N` | read no further than N hops from the seed |
| `--area`, `--site` | read only this SPB area or site |
| `--no-expand` | the fabric only, follow no LLDP |
| `--workers`, `--pace` | how hard to go at it. Four at a time by default, on purpose |

`plan` exits 1 when something critical is on the plan, 2 when it could not
start. That is what to key a scheduled check off - though netmapper itself runs
as a person, never as a service account (decision 0021).

## Read-only, twice over

netmapper only ever composes `show` commands, and every one of them is checked
against the platform's read verbs by `fabric_weft.session` before it reaches a
transport. There is no flag that widens that, here or there: a command netmapper
got wrong is refused before there is a socket.

## Credentials

Your own, every run. From `NETMAPPER_USER` / `NETMAPPER_PASSWORD`, or asked for
at the prompt. Never from a file: netmapper refuses to start if it finds
anything password-shaped in `netmapper.toml`.

## Configuring it

Everything has a working default; `netmapper.toml` is optional. Copy
[netmapper.toml.example](netmapper.toml.example) next to where you run it, or
to `~/.config/netmapper/netmapper.toml`. The thing most worth setting is site
names, which decide how the plan is grouped.

## The plan

One topology, four layers, and **the geometry never moves when you switch
layers** - so the picture you learned stays the picture you are reading.

| Layer | On the node | On the link |
|---|---|---|
| Physical (default) | name, model | port each end, speed, MLT/SMLT |
| Fabric | nickname, area, BEB/BCB | I-SIDs, vIST pairing, adjacency |
| Routing | VRFs present | VRFs carried |
| Inventory | model, release, serial, uptime | - |

Every link carries the source that produced it, so the plan never draws a hint
as a fact. A device nobody could log into is still on the plan, marked, with
the reason beside it - a plan with holes in it beats no plan.

End devices are on no layer. There are thousands of them, and they are what
`find` answers.

## Platforms

| | |
|---|---|
| Fabric Engine / VOSS | full - the flagship |
| anything else | a marked node: what was seen, by whom, and the vendor from its MAC (offline) |

BOSS/ERS and Junos are designed for and not written: they wait on parsers in
fabric-weft and on real captures to write them against. Nothing here maps
command output that nobody has seen (decision 0010).

## Developing it

```
pytest            # the suite replays real captures from the fabric-weft checkout
ruff check src tests tools
mypy
```

The tests need [fabric-weft](../fabric-engine-parser) as a sibling checkout for
its captures; without it the ones that need a switch's output skip. None of them
need an SSH stack, a switch, or the session layer installed.

Every choice in here has a numbered record in
[docs/decisions/](docs/decisions/), and [DESIGN.md](DESIGN.md) is the shape of
the whole thing in one page. Read those two before changing anything
structural: most of what looks arbitrary is load-bearing.

[QUESTIONS.md](QUESTIONS.md) is what is waiting on a decision that is not the
code's to make.
