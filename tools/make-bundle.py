#!/usr/bin/env python3
"""Build the one file you can carry to a jump host: `netmapper.pyz`.

A jump host in this estate is a machine where `pip install` is a ticket and an
outbound connection to an index is not going to happen. It does have Python.
So the delivery that actually works is a zipapp: one file, copied over by share
or scp, run as `python netmapper.pyz plan <seed>`.

What goes in: netmapper itself and fabric-weft - parsers and session layer
both, stdlib only at their core, so they travel - and the offline OUI table.
What does not:
netmiko and paramiko, which are compiled underneath and must match the host's
Python and OpenSSL. Those are the jump host's own install, and `netmapper.dial`
already says so in one sentence when they are missing - as do the parts of this
tool that need no network at all (`show`, `drift`, re-rendering a stored run),
which work from the bundle alone.

The archive is byte-for-byte reproducible: files in sorted order, one fixed
timestamp, no build host anywhere in it. Two people building from the same
commit get the same bundle, which is how you answer "is this the one we
tested?" without trusting a file name.

    python3 tools/make-bundle.py                 # -> dist/netmapper-<version>.pyz
    python3 tools/make-bundle.py --out /tmp/nm.pyz
    python3 tools/make-bundle.py --check         # build, then run --version from it
    python3 tools/make-bundle.py --mail          # also dist/netmapper-bundle-<version>.py

`--mail` writes the same bundle a second way: plain ASCII, self-extracting,
SHA-256 inside. A `.pyz` is a zip, and a zip is what a mail gateway strips or
quarantines - which is the only route to some of these hosts. On the far side
`python3 netmapper-bundle-<version>.py` checks the checksum and writes
`netmapper.pyz` out, and from there it is the file above. The shape is
TRuffle's `tools/make-bundle.py`, which solved this first.

Standard library only, on purpose: the thing that builds the bundle for a
machine that cannot install anything cannot itself need an install.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import importlib.util
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SHEBANG = b"#!/usr/bin/env python3\n"
# A fixed date in the zip entries, so the bundle is a function of its contents.
# 1980-01-01 is the earliest a zip can record.
TIMESTAMP = (1980, 1, 1, 0, 0, 0)
SKIP = ("__pycache__", ".pyc", ".pyo", ".DS_Store")

MAIN = """\
# Entry point for the zipapp. Keep this boring, and 3.6-compatible: it runs on
# whatever Python the jump host has, before anything of ours has had a chance to
# explain itself. A jump host where `python3` is 3.6 or 3.9 is the normal case,
# and `ImportError: cannot import name 'StrEnum'` is not a thing to hand
# somebody at 2am - so the floor is checked here, in the one file that can still
# be parsed and run by those versions.
import sys

MINIMUM = (3, 11)

if sys.version_info < MINIMUM:
    sys.stderr.write(
        "netmapper needs Python %d.%d or newer; this is %s.\\n"
        "Try another interpreter on this host, e.g. python3.11 netmapper.pyz ...\\n"
        % (MINIMUM[0], MINIMUM[1], sys.version.split()[0])
    )
    sys.exit(2)

from netmapper.cli import main  # noqa: E402 - only after the version check

sys.exit(main())
"""


def version() -> str:
    """The version in pyproject.toml, read without a TOML parser on old Pythons."""
    text = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
    found = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    return found.group(1) if found else "0"


# The library that travels with netmapper, and where to look for it: the
# sibling checkout first, then wherever it is installed. It carries the session
# layer as `fabric_weft.session` (0024), so there is one of these, not two.
LIBRARIES = {
    "fabric_weft": (
        "fabric-engine-parser",
        "netmapper parses nothing and opens no session without it (0004, 0024)",
    ),
}


def library(package: str) -> Path:
    """Where a bundled library's package lives: the sibling checkout, or the install."""
    checkout, why = LIBRARIES[package]
    sibling = ROOT.parent / checkout / "src" / package
    if sibling.is_dir():
        return sibling
    spec = importlib.util.find_spec(package)
    if spec is None or not spec.origin:
        raise SystemExit(
            f"{checkout} is neither a sibling checkout (../{checkout}) nor importable "
            f"here, and {why}."
        )
    return Path(spec.origin).resolve().parent


def fabric_weft() -> Path:
    """Kept as its own name: the bundle test and older scripts call it."""
    return library("fabric_weft")


def wanted(path: Path) -> bool:
    return path.is_file() and not any(part in str(path) for part in SKIP)


def contents() -> list[tuple[str, Path]]:
    """Every file that goes in, as (name inside the archive, path on disk)."""
    packages = [
        ("netmapper", ROOT / "src" / "netmapper"),
        *((name, library(name)) for name in LIBRARIES),
    ]
    files: list[tuple[str, Path]] = []
    for name, directory in packages:
        if not directory.is_dir():
            raise SystemExit(f"no {name} to bundle: {directory} is not there")
        for path in sorted(directory.rglob("*")):
            if wanted(path):
                files.append((f"{name}/{path.relative_to(directory).as_posix()}", path))
    return sorted(files)


def build(out: Path) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    payload = out.with_suffix(".zip.tmp")
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in contents():
            info = zipfile.ZipInfo(name, date_time=TIMESTAMP)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, path.read_bytes())
        entry = zipfile.ZipInfo("__main__.py", date_time=TIMESTAMP)
        entry.compress_type = zipfile.ZIP_DEFLATED
        entry.external_attr = 0o644 << 16
        archive.writestr(entry, MAIN)

    out.write_bytes(SHEBANG + payload.read_bytes())
    payload.unlink()
    out.chmod(0o755)
    return out


# ----------------------------------------------------------- the mailable form

# A zipapp is a zip, and a zip is what a mail gateway strips. This is the same
# bundle as plain ASCII: a base64 payload inside a small extractor that checks a
# SHA-256 and writes `netmapper.pyz` out. The shape is TRuffle's
# `tools/make-bundle.py`, which solved this first for that tool.
#
# Two deliberate differences from TRuffle's. This carries the zipapp rather than
# the source tree, because netmapper's delivery is one runnable file and not a
# folder - so there is nothing to merge, nothing to delete and no manifest to
# keep. And there is no build time in it: the bundle is a function of its
# contents and nothing else, so two people building from one commit get the same
# bytes, which is what makes "is this the one we tested?" a question `cmp` can
# answer (0019).
EXTRACTOR = '''\
#!/usr/bin/env python3
"""netmapper %(version)s - self-extracting bundle. No install, no network.

    python3 %(name)s              write netmapper.pyz here
    python3 %(name)s /srv/net     write it there
    python3 %(name)s --list       show what is inside and stop

Then:   python3 netmapper.pyz plan <seed>

The payload is base64 of the zipapp, checked against the SHA-256 below, so a
mail client that mangled this file is caught before anything is written. This
part is standard library and runs on any Python 3; the version netmapper itself
needs is checked by the zipapp, once this has put it on disk.
"""
import base64
import hashlib
import io
import os
import sys
import zipfile

SHA256 = "%(sha256)s"
VERSION = "%(version)s"
NAME = "netmapper.pyz"
PAYLOAD = """
%(payload)s
"""


def unpacked():
    """The payload, or a message saying the file did not survive the trip."""
    raw = base64.b64decode("".join(PAYLOAD.split()))
    actual = hashlib.sha256(raw).hexdigest()
    if actual != SHA256:
        sys.exit(
            "ERROR: this bundle is damaged - the checksum does not match.\\n"
            "       expected %%s\\n"
            "       got      %%s\\n"
            "       Ask for it again, and save the attachment rather than copying the text."
            %% (SHA256, actual)
        )
    return raw


def listing(raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        entries = sorted(archive.infolist(), key=lambda entry: entry.filename)
        for entry in entries:
            print("%%8d  %%s" %% (entry.file_size, entry.filename))
    print("")
    print("netmapper %%s, %%d files, SHA-256 %%s" %% (VERSION, len(entries), SHA256))


def main(argv):
    raw = unpacked()
    if argv[1:2] == ["--list"]:
        listing(raw)
        return 0

    target = os.path.abspath(argv[1]) if len(argv) > 1 else os.getcwd()
    if not os.path.isdir(target):
        sys.exit("ERROR: %%s is not a directory." %% target)
    path = os.path.join(target, NAME)

    was = ""
    if os.path.isfile(path):
        with open(path, "rb") as handle:
            was = hashlib.sha256(handle.read()).hexdigest()
    if was == SHA256:
        print("netmapper %%s is already at %%s, unchanged." %% (VERSION, path))
        return 0

    with open(path, "wb") as handle:
        handle.write(raw)
    os.chmod(path, 0o755)
    print("netmapper %%s -> %%s%%s" %% (VERSION, path, "   (replaced)" if was else ""))
    print("SHA-256 %%s" %% SHA256)
    print("")
    print("Next:  python3 %%s plan <seed>" %% path)
    print("       python3 %%s --help" %% path)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
'''


def mailable(bundle: bytes, name: str) -> str:
    """The self-extracting text file: a function of the bundle and nothing else."""
    payload = base64.b64encode(bundle).decode("ascii")
    return EXTRACTOR % {
        "version": version(),
        "name": name,
        "sha256": hashlib.sha256(bundle).hexdigest(),
        "payload": "\n".join(payload[at : at + 76] for at in range(0, len(payload), 76)),
    }


def recorded_sha(path: Path) -> str:
    """The SHA-256 inside a mailable bundle already on disk, or empty if there is none."""
    try:
        head = path.read_text(encoding="ascii", errors="replace")[:4096]
    except OSError:
        return ""
    found = re.search(r'^SHA256 = "([0-9a-f]+)"', head, re.MULTILINE)
    return found.group(1) if found else ""


def write_mailable(bundle: Path, out: Path, *, force: bool) -> int:
    """Wrap the zipapp, refusing to put two different builds under one name.

    Two bundles with the same file name is how somebody installs the one they
    did not mean to, and a version number in the name is only a promise if
    building twice cannot quietly break it. Same contents: nothing to do.
    """
    raw = bundle.read_bytes()
    text = mailable(raw, out.name)
    digest = hashlib.sha256(raw).hexdigest()
    was = recorded_sha(out)
    if was and was == digest:
        print(f"{out} is already up to date (same contents).")
        return 0
    if was and not force:
        print(
            f"ERROR: {out} exists and holds a DIFFERENT build.",
            "       Two bundles must never share a name - somebody would install the wrong one.",
            f"       Bump version in pyproject.toml (now {version()}), or pass --force.",
            sep="\n",
            file=sys.stderr,
        )
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="ascii", newline="\n")
    size = len(text.encode("ascii"))
    print(f"{out}  ({size // 1024} KiB of plain text, mailable)")
    print(f"on the far side:  python3 {out.name}")
    return 0


def check(bundle: Path) -> int:
    """Run the bundle the way the jump host will, and print what it says."""
    done = subprocess.run(  # our own file, our own interpreter
        [sys.executable, str(bundle), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    print((done.stdout + done.stderr).strip())
    return done.returncode


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", type=Path, help="where to write the bundle")
    parser.add_argument("--check", action="store_true", help="run --version from the bundle")
    parser.add_argument(
        "--mail",
        action="store_true",
        help="also write the self-extracting .py, for a host reached only by mail",
    )
    parser.add_argument(
        "--force", action="store_true", help="overwrite a mailable bundle of the same name"
    )
    args = parser.parse_args(argv)

    out = args.out or ROOT / "dist" / f"netmapper-{version()}.pyz"
    bundle = build(out)
    size = bundle.stat().st_size
    print(f"{bundle}  ({size // 1024} KiB, {len(contents()) + 1} files)")
    print("copy it over, then: python3 netmapper.pyz plan <seed>")

    if args.mail:
        letter = out.with_name(f"netmapper-bundle-{version()}.py")
        failed = write_mailable(bundle, letter, force=args.force)
        if failed:
            return failed
    return check(bundle) if args.check else 0


if __name__ == "__main__":
    raise SystemExit(main())
