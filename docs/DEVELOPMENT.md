# Development

How to work on netmapper. [DESIGN](../DESIGN.md) is what it is and why;
[REFERENCE](REFERENCE.md) is what it does; this is how to change it.

## Getting set up

```bash
pip install -e ../fabric-engine-parser && pip install -e '.[dev]'
```

[fabric-weft](../../fabric-engine-parser) is the sibling library: the parsers
**and** the session layer. It must be a checkout beside this one, not a wheel,
because the test suite replays its captures out of `tests/fixtures`.

## The four checks

Run all four before every commit. They are the same four CI would run.

```bash
.venv/bin/python -m ruff format src tests tools
```

```bash
.venv/bin/python -m ruff check src tests tools
```

```bash
.venv/bin/python -m mypy
```

```bash
.venv/bin/python -m pytest -q
```

mypy is `strict = true` over `src`, `tests` and `tools` - the tests are typed
too, because a test that lies about its types is a test that stops catching
things. Line length is 100.

Coverage, when you want to know what a change left untested:

```bash
.venv/bin/python -m coverage run --source=src -m pytest -q && .venv/bin/python -m coverage report --show-missing --skip-covered
```

## The test suite

Four kinds of test, and the distinction matters:

- **Replayed captures.** `tests/conftest.py` fakes an SSH session by replaying
  fabric-weft's fixture directories: one directory per device, one file per
  command, real output from a real lab. `estate({address: fixture_dir})` builds
  a whole network of them. A command a fixture does not have fails the way a
  device that refuses it fails, which is the honest behaviour to test against.
- **Plans built by hand**, for the shapes a rule is about - two boxes with one
  address, a chain with a cut vertex. Capturing those would mean breaking a lab
  on purpose.
- **The estate**, `tests/test_scale.py`: 168 devices, 312 links, twelve sites.
  Three devices never catch the thing that actually breaks a plan, which is
  shape - a tier laid out as one row of thirty, a canvas six times wider than
  it is tall. It also holds a wall-clock budget, loose enough not to flap and
  tight enough to catch an accidental quadratic.
- **The bundle**, `tests/test_bundle.py`: builds it, unpacks it into a clean
  directory, runs the launcher out of what landed, and checks the things that
  make it trustworthy - that no file of fabric-weft's is in it, that two builds
  are the same bytes, that an update removes what was dropped and leaves the
  site's own files alone, and that a reflowed file is refused (0033).

Without the fabric-weft checkout, the tests that need a switch's output skip
rather than fail. None of them need an SSH stack, a switch, or the session layer
installed.

### Fixtures are real captures. Always.

Decision [0010](decisions/0010-fixtures.md) is the one to break least: no test
in here may contain invented command output. If a capture does not exist,
either get one, or derive it from vendor documentation **in a fixture directory
whose name says so** (fabric-weft's `doc-derived-9.x` is the precedent), or do
not run that command. Plausible-looking output is how a parser passes its tests
and fails on the day somebody needs the plan.

## Where things live

```
netmapper/
├── src/netmapper/
│   ├── cli.py                  # plan / find / drift / runs / show / commands
│   ├── config.py               # netmapper.toml, and credentials that never touch it
│   ├── commands.py             # commands.toml: what gets sent, per platform and release
│   ├── names.py                # host name patterns: roles, and who may be dialled
│   ├── dial.py                 # the adapter onto fabric_weft.session; ICMP here
│   ├── model.py                # devices, links, evidence, findings, the snapshot
│   ├── collect.py              # discovery: the crawl, its bounds, claims into links
│   ├── platforms/              # base.py (the contract), fabric_engine.py, boss.py, junos.py
│   ├── graph.py                # components, articulation points, bridges
│   ├── site.py                 # grouping by name prefix and SPB area
│   ├── layout.py               # tiered placement, deterministic
│   ├── layers.py               # the four projections
│   ├── locate.py               # find
│   ├── drift.py  rules.py  store.py  anonymize.py  oui.py
│   └── render/                 # html.py, drawio.py, svg.py, term.py
├── netmapper                   # the launcher: run an unpacked copy, no install
├── tools/make-bundle.py        # the one self-extracting file that rebuilds this tree
├── docs/decisions/             # one numbered record per decision
└── tests/
```

## Adding things

**A rule** is a function from a `Plan` to `Finding`s, and one line in
`rules.RULES`. Each finding names the devices it is about, the evidence, and
what to do about it - it is drawn on the plan, not printed in a report beside
it. Give it a test for the shape it fires on *and* one for a shape it must not
fire on; a rule that cries wolf is worse than no rule.

**A platform** implements the `Platform` protocol in `platforms/base.py`:
`key`, `netmiko_device_type`, `probe` - the one command that makes that family
introduce itself - `defaults`, the `commands.Defaults` declaring every command
it sends, plus `identifies(banner)` and `collect(runner, device, *, deep,
keep_routes)`. `identifies` is handed any probe's output and any
neighbour's LLDP system description, not only its own probe's reply, so it must
match on words that belong to that family alone (0032). It
fills in a `Device` and returns `Claim`s about what it can see; it resolves
nothing - turning claims into links is `collect`'s job once every device has
been read. A command it cannot run goes on `device.problems` and the rest
carries on. **Parsing belongs to fabric-weft**, not here: netmapper maps
records onto the model and nothing else. Note that `fabric_weft.parse(command,
text)` dispatches on command text alone, and `show sys-info`, `show mlt`,
`show lldp neighbor` and `show interfaces` exist on more than one family with
completely different output - so the non-Fabric-Engine parsers are exported by
name and called directly, which is what netmapper has always done anyway.

**Its commands go in `defaults`, grouped** (0035). A group is a point in time
rather than a category: `identity` runs first and on its own, because the
release it answers with is what picks the commands for everything after it, and
a group nobody asks for - the per-VRF route table, `find`'s volatile tables - is
one the platform runs itself. Take the commands from `self._steps(*groups,
release=device.release)`, never from a constant, or `commands.toml` cannot
correct them. Every label you declare is a label somebody can override and
netmapper will validate, so one label is one parser; two labels sharing a parser
is fine, one label meaning two shapes of output is not. Accept a `Catalogue` in
`__init__` and add the class to `platforms.platforms()`.

Register it in `platforms.PLATFORMS` **in confidence order**: that is the order
`identify` tries, and it is also the order of how much the captures justify.
Write down in a decision record what evidence stands behind it, in the terms
0031 uses - a real capture, a work capture, or vendor documentation - because a
reader of a plan needs to know which.

**A vendor** is those two halves and nothing else: a parser in fabric-weft and a
platform module here, which is code and needs captures - and its commands, which
are a file. `commands.VERBS` already allows `display` as well as `show`, so a
Comware or VRP family needs no change to the read-only guard. What is
deliberately *not* configurable is the banner words that recognise a family, the
netmiko profile, and the order commands run in.

**A renderer** takes the plan and the geometry from `layout.arrange` and adds no
positions of its own. All of them must agree on the geometry, because the
promise is that the picture does not move between layers or between formats.

**A field on the snapshot** needs to survive the round trip (`to_jsonable` /
`plan_from_jsonable` handle nested dataclasses through `model._NESTED`), be
replaced by `anonymize` if it could identify anybody, be reported by `drift` if
a person would want to know it changed, and be written down in a decision
record if it costs real space.

## The invariants

Break these and the tool is a different tool:

1. **Read-only, forever.** Only `show` commands, and the guard is the session
   layer's, not netmapper's. There is no flag that widens it.
2. **Nothing leaves the host** except SSH to the devices and one DNS lookup in
   `find`. No vendor API, no telemetry, no CDN in the HTML.
3. **The credentials are a person's**, held in memory for one run, never on
   disk, never in a `repr`.
4. **Determinism.** Two runs of the same input produce the same bytes: the
   layout, the file names, the bundle. `--anonymize` is swept for leaks before
   anything is written, and the CLI writes nothing if the sweep finds one.
5. **A gap is drawn, not hidden.** An unreadable device is still a node, with
   its reason; a scope limit is a finding naming what it left out.
6. **No invented output.** See 0010, above.
7. **Every session is counted.** One run opens at most `--max-sessions`
   sessions, the second login a mis-guessed platform costs included (0028,
   0032). A device the budget did not reach is a finding, never a quiet skip.

## Decision records

Every choice has a numbered record in [decisions/](decisions/), and they are the
real specification - read the ones a change touches before changing it. The
convention, which `docs/decisions/README.md` states:

- One file per decision, numbered, **never rewritten**.
- A decision that changes gets a *new* record that supersedes the old one; the
  old one keeps its reasoning and gains a single `**Superseded by NNNN.**` line
  under its title, so nobody reads a dead decision as a live one.
- A record says what was decided, what it cost, and what it rules out. A number
  in it should be one somebody measured.

Keep [QUESTIONS.md](../QUESTIONS.md) current as well: it is what is waiting on a
decision that is not the code's to make, and each entry says what was done in
the meantime so nothing is blocked waiting for an answer.

## Building the bundle

```bash
python3 tools/make-bundle.py
```

One self-extracting text file in `dist/`, carrying this repository's git-tracked
tree and nothing else - fabric-weft has its own bundle in its own repository
(0033). It is a function of the contents alone - no build time, no host name -
so the same commit gives the same bytes. Two different builds will not share a
file name: it refuses rather than overwrite, and tells you to bump `__version__`
in `src/netmapper/__init__.py`, which has to agree with `pyproject.toml`.

Commit before building: only tracked files are packed, and anything uncommitted
or untracked is listed as it is skipped. `--out DIR` writes somewhere else,
`--force` replaces a bundle of the same name.

The configuration block at the top of the file is the only part that differs
from fabric-weft's bundler - the same `Part`, `SITE_FILES`, `EXAMPLES`, `NOTES`
machinery - so a fix to one is a fix worth carrying to the other.

`./netmapper`, the launcher, is the one file in here that is **not** checked by
ruff and mypy: it has no `.py` extension, on purpose, because it has to stay
parseable by a Python 3.8 that will reject the rest of this code. What holds it
honest is `tests/test_bundle.py`, which runs it out of an unpacked bundle, on an
old interpreter, and without fabric-weft.

## Out of scope, permanently

No web server, no database, no async framework, no daemon, no config push of any
kind, no JavaScript build step, no Docker, and no call that leaves the host.
