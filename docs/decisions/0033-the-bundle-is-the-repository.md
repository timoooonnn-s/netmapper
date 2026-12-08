# 0033 - The bundle is the repository, and it carries only netmapper

**2026-12-08**

**Replaces the zipapp.** Supersedes the delivery half of 0018 ("the bundle
carries netmapper, fabric-weft and the runner library") and the `.pyz` described
in the old `tools/make-bundle.py`. 0018's reasoning about *dependencies* stands;
only what the bundle contains and what shape it has changed.

## Context

netmapper's bundle was a zipapp: `dist/netmapper-<version>.pyz`, one runnable
file carrying netmapper *and* fabric-weft, with an optional `--mail` wrapper
that base64-encoded the zip into a text file so a mail gateway would pass it.

It worked, and it was the wrong artifact twice over.

**It was not the shape the estate already uses.** TRuffle and fabric-weft each
ship one self-extracting text file that *rebuilds the repository* on the target:
move the file to the server, run it there, and the tree is on disk - source,
tests, records and all - updatable by running a newer bundle in the same place.
That is the workflow in use on these hosts, the one the owner's other tools
established, and a `.pyz` is not it. A deployment nobody runs the way the others
are run is a deployment that does not work, whatever its properties are.

**It carried a copy of fabric-weft.** fabric-weft is a separate project, in its
own repository, in the company's own GitLab, with other tools depending on it,
and it has a bundle of its own built by its own `tools/make-bundle.py`. A copy
inside netmapper's bundle is a second truth about which version of the parsers
and the session layer a host is running - and the parsers are the half of this
tooling that four projects share. The one time vendoring is right is
pre-migration-checker, which cannot install anything at all and says so in its
own record; netmapper is not that case, because the host that gets netmapper can
be given two files as easily as one.

## Decision

**One self-extracting text file that rebuilds this repository**, built by
`tools/make-bundle.py`, which is fabric-weft's bundler with netmapper's
configuration block:

```
python3 tools/make-bundle.py            ->  dist/netmapper-bundle-<version>.py
python3 netmapper-bundle-<version>.py       on the far side: ./netmapper appears
python3 netmapper-bundle-<version>.py DIR   unpack or update exactly there
python3 netmapper-bundle-<version>.py --list
```

Plain ASCII, a base64 tar.gz of the git-tracked tree with a SHA-256 the
extractor checks before it writes anything, deterministic (no timestamps, no
owners, no build host), and it refuses to put two different builds under one
name. Run inside an existing copy it updates in place, removing files a newer
version dropped - but only files a bundle installed, which is what the
`.netmapper-files` manifest is for.

**It carries netmapper and nothing else.** fabric-weft comes from fabric-weft's
own bundle, unpacked beside this one or installed; netmiko and paramiko are the
jump host's own, as they always were. The unpacker says which of those two cases
the host is in rather than leaving it to be discovered later.

**The site's own files are never packed, overwritten or removed**:
`netmapper.toml` is somebody's site names and pace, and `plans/` and `runs/` are
the evidence of their runs. A tool that eats that is not one to put on a jump
host.

**A new root launcher, `./netmapper`, is how an unpacked copy is run.** It puts
`src/` on the path, finds fabric-weft (installed, else unpacked as a sibling),
and checks the 3.11 floor before importing anything of ours - so a host with
Python 3.9 gets one sentence instead of `cannot import name 'StrEnum'`. This is
what the zipapp's `__main__.py` used to do, in the file TRuffle puts it in.
**Nothing is installed**: on these hosts `pip install` is a ticket and an index
is not reachable, so the tree has to run as it lands.

## Consequences

- Delivery is now two files for a complete install, not one: netmapper's bundle
  and fabric-weft's. That is the honest count - it always was two projects - and
  the unpacker names the second one, with the path it expects it at.
- The far side gets the tests and the decision records too. The tests replay
  fabric-weft's captures, so they skip unless that checkout is a sibling; that
  is a development dependency and it stays one.
- A host can build the next bundle itself: `tools/make-bundle.py` ships, and it
  needs git and the standard library.
- The `.pyz` is gone, and with it `--check`, `--mail` and the `__main__.py`
  entry point. One artifact, one way to run it.
- 276 KB of ASCII for 87 files, which no mail gateway has an opinion about.
