"""The jump-host bundle: one text file that rebuilds this repository (0033).

The delivery that works on these hosts is the one the other tools already use:
one file, moved to the server, run there, and the whole repository is on disk -
TRuffle's shape, and fabric-weft's. So the tests are about that file, and the
four properties that make it trustworthy rather than merely convenient:

*It carries netmapper and nothing else.* fabric-weft is a separate repository
with a bundle of its own, and a copy of it in here would be a second truth
about which parsers a host is running.

*It runs as it lands.* No `pip install`, which on a jump host is a ticket.

*It never touches the site's own files*, and it can be run again to update.

*The same source gives the same bytes*, so "is this the bundle we tested?" is a
question `cmp` can answer (0019).
"""

from __future__ import annotations

import base64
import gzip
import hashlib
import importlib.util
import io
import os
import re
import stat
import subprocess
import sys
import tarfile
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
BUILDER = ROOT / "tools" / "make-bundle.py"


def _builder() -> types.ModuleType:
    """Import `tools/make-bundle.py`, whose name is not an identifier."""
    spec = importlib.util.spec_from_file_location("make_bundle", BUILDER)
    if spec is None or spec.loader is None:  # pragma: no cover - it is right there
        pytest.skip("no bundle builder in this checkout")
    module = importlib.util.module_from_spec(spec)
    # In sys.modules before it is executed: with string annotations (3.14's
    # dataclasses resolves them through sys.modules), a module that is not
    # there cannot have a dataclass in it.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def bundle(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The bundle, built from this checkout the way a release is built."""
    builder = _builder()
    try:
        out: Path = builder.build(tmp_path_factory.mktemp("dist"))
    except builder.BundleError as exc:  # pragma: no cover - a checkout without git
        pytest.skip(str(exc))
    return out


def _members(bundle: Path) -> list[tarfile.TarInfo]:
    """What is actually inside: the base64 payload, unpacked."""
    text = bundle.read_text(encoding="ascii")
    payload = text.split('PAYLOAD = """')[1].split('"""')[0]
    raw = base64.b64decode("".join(payload.split()))
    assert hashlib.sha256(raw).hexdigest() == _recorded(bundle)
    with tarfile.open(fileobj=io.BytesIO(gzip.decompress(raw))) as tar:
        return tar.getmembers()


def _recorded(bundle: Path) -> str:
    found = re.search(r'^SHA256 = "([0-9a-f]+)"', bundle.read_text(encoding="ascii"), re.M)
    assert found is not None
    return found.group(1)


def _unpack(
    bundle: Path, target: Path, *, python: str | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [python or sys.executable, str(bundle), str(target)],
        capture_output=True,
        text=True,
        check=False,
    )


# ------------------------------------------------------- what is in it, and what is not


def test_the_bundle_is_one_plain_ascii_file(bundle: Path) -> None:
    """A zip is what a mail gateway strips; text is not. That is the whole point."""
    raw = bundle.read_bytes()
    assert bundle.name == "netmapper-bundle-0.2.0.py"
    assert raw.decode("ascii")  # raises if anything in it is not ASCII
    assert raw.startswith(b"#!/usr/bin/env python3\n")
    assert b"\r" not in raw


def test_nothing_from_fabric_weft_is_in_it(bundle: Path) -> None:
    """The library is a separate repository with a bundle of its own (0033).

    A copy in here would be a second truth about which version of the parsers a
    host is running, and the parsers are the half of this estate's tooling that
    four other projects share. netmiko and paramiko are compiled and belong to
    the jump host, as they always did.
    """
    names = [member.name for member in _members(bundle)]
    assert not [name for name in names if "fabric_weft" in name]
    assert not [name for name in names if name.startswith(("netmiko/", "paramiko/", "vendor/"))]
    # Stricter, and the one that cannot be argued with: every file in the
    # bundle is a file of this repository.
    tracked = set(
        subprocess.run(
            ["git", "-C", str(ROOT), "ls-files"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.split()
    )
    assert set(names) <= tracked


def test_it_carries_the_repository_the_launcher_included(bundle: Path) -> None:
    """ "It builds the whole repo" is the promise - source, tests, records and all."""
    members = {member.name: member for member in _members(bundle)}
    for name in (
        "netmapper",  # the launcher, which is how an unpacked copy is run
        "src/netmapper/cli.py",
        "src/netmapper/platforms/junos.py",
        "src/netmapper/data/oui.tsv",  # the offline vendor table
        "pyproject.toml",
        "netmapper.toml.example",
        "README.md",
        "docs/REFERENCE.md",
        "docs/decisions/0033-the-bundle-is-the-repository.md",
        "tests/test_collect.py",
        "tools/make-bundle.py",  # so the next bundle can be built on the far side
    ):
        assert name in members, name
    assert members["netmapper"].mode & stat.S_IXUSR, "the launcher has to be executable"
    assert members["src/netmapper/cli.py"].mode & stat.S_IXUSR == 0


def test_the_sites_own_files_are_never_packed(bundle: Path) -> None:
    """Somebody's `netmapper.toml` is their site names; `plans/` is their evidence."""
    names = [member.name for member in _members(bundle)]
    assert "netmapper.toml" not in names
    assert not [name for name in names if name.startswith(("plans/", "runs/", "dist/", ".venv/"))]
    assert not [name for name in names if "__pycache__" in name or name.endswith(".pyc")]


def test_two_builds_are_the_same_file(bundle: Path, tmp_path: Path) -> None:
    """No build host and no timestamp in the payload (0019)."""
    again = _builder().build(tmp_path)
    assert again.read_bytes() == bundle.read_bytes()


def test_two_different_builds_may_not_share_one_name(bundle: Path, tmp_path: Path) -> None:
    """A version in the file name is only a promise if building cannot break it."""
    builder = _builder()
    same_name = tmp_path / bundle.name
    same_name.write_text(bundle.read_text().replace(_recorded(bundle), "0" * 64))
    with pytest.raises(builder.BundleError, match="DIFFERENT contents"):
        builder.build(tmp_path)
    assert builder.build(tmp_path, force=True).read_bytes() == bundle.read_bytes()


# --------------------------------------------------------------- the far side


def test_it_unpacks_the_repository_and_runs_as_it_lands(bundle: Path, tmp_path: Path) -> None:
    """One file, moved to the server, run there - and the tool is there.

    No install, no `PYTHONPATH`: the launcher puts `src/` on the path itself,
    which is what makes a host where `pip install` is a ticket a host netmapper
    can be used on at all.
    """
    target = tmp_path / "netmapper"
    done = _unpack(bundle, target)
    assert done.returncode == 0, done.stderr
    assert (target / "src" / "netmapper" / "cli.py").is_file()
    assert (target / ".netmapper-files").is_file()
    assert "nothing to install" in done.stdout

    ran = subprocess.run(
        [sys.executable, str(target / "netmapper"), "--version"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(target),
    )
    assert ran.returncode == 0, ran.stderr
    assert ran.stdout.startswith("netmapper ")


def test_it_says_whether_the_library_it_needs_is_there(bundle: Path, tmp_path: Path) -> None:
    """The one thing a reader of the output has to be told, since it is not in here."""
    target = tmp_path / "netmapper"
    done = _unpack(bundle, target)
    assert "fabric-engine-parser" in done.stdout
    assert "installed" in done.stdout  # it is, in this checkout's venv


def test_unpacking_twice_changes_nothing(bundle: Path, tmp_path: Path) -> None:
    """Running it again is how a copy is updated, so it has to be dull."""
    target = tmp_path / "netmapper"
    _unpack(bundle, target)
    before = (target / "src" / "netmapper" / "cli.py").stat().st_mtime_ns
    done = _unpack(bundle, target)
    assert done.returncode == 0
    assert "file(s) unchanged" in done.stdout
    assert "created" not in done.stdout
    assert (target / "src" / "netmapper" / "cli.py").stat().st_mtime_ns == before


def test_a_file_the_new_version_dropped_is_removed(bundle: Path, tmp_path: Path) -> None:
    """Only files a bundle installed, which is what the manifest is for.

    A module deleted upstream has to disappear from the copy on the host too, or
    an import finds yesterday's code; anything else in that folder is not ours
    to delete.
    """
    target = tmp_path / "netmapper"
    _unpack(bundle, target)
    gone = target / "src" / "netmapper" / "was_here.py"
    gone.write_text("# installed by an older bundle\n")
    manifest = target / ".netmapper-files"
    manifest.write_text(manifest.read_text() + "src/netmapper/was_here.py\n")

    done = _unpack(bundle, target)
    assert "removed src/netmapper/was_here.py" in done.stdout
    assert not gone.exists()


def test_the_sites_own_files_survive_an_update(bundle: Path, tmp_path: Path) -> None:
    """A tool that eats the evidence of a previous run is not one to put on a jump host."""
    target = tmp_path / "netmapper"
    _unpack(bundle, target)
    config = target / "netmapper.toml"
    config.write_text('seed = "10.99.0.11"\n')
    # The commands somebody corrected for their own gear are theirs too (0035).
    commands = target / "commands.toml"
    commands.write_text('[boss.steps]\ninterfaces = "show interfaces all"\n')
    (target / "plans").mkdir()
    plan = target / "plans" / "run.json"
    plan.write_text("{}")

    done = _unpack(bundle, target)
    assert done.returncode == 0
    assert config.read_text() == 'seed = "10.99.0.11"\n'
    assert commands.read_text() == '[boss.steps]\ninterfaces = "show interfaces all"\n'
    assert plan.read_text() == "{}"


def test_listing_shows_the_contents_and_writes_nothing(bundle: Path, tmp_path: Path) -> None:
    done = subprocess.run(
        [sys.executable, str(bundle), "--list"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(tmp_path),
    )
    assert done.returncode == 0
    assert "src/netmapper/cli.py" in done.stdout
    assert list(tmp_path.iterdir()) == []


def test_a_mangled_bundle_is_refused_rather_than_written(bundle: Path, tmp_path: Path) -> None:
    """A mail client that reflowed the text must not produce a half-right tool."""
    text = bundle.read_text()
    at = text.index('PAYLOAD = """') + 400
    damaged = tmp_path / bundle.name
    damaged.write_text(text[:at] + ("A" if text[at] != "A" else "B") + text[at + 1 :])
    target = tmp_path / "netmapper"

    done = _unpack(damaged, target)
    assert done.returncode != 0
    assert "damaged" in done.stderr
    assert not target.exists()


# ------------------------------------------------------------- the launcher


def test_the_launcher_checks_the_python_floor_before_importing_anything() -> None:
    """A jump host where `python3` is 3.9 is the normal case, not the odd one.

    The check is in the launcher because that is the one file such an
    interpreter can still parse. `ImportError: cannot import name 'StrEnum'` is
    not a thing to hand somebody at two in the morning.
    """
    text = (ROOT / "netmapper").read_text()
    assert "MINIMUM = (3, 11)" in text
    assert text.index("sys.exit(2)") < text.index("from netmapper.cli import main")

    done = subprocess.run(
        ["/usr/bin/python3", str(ROOT / "netmapper"), "--version"],
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode == 0:  # pragma: no cover - a mac where /usr/bin/python3 is new
        pytest.skip("/usr/bin/python3 is new enough to run netmapper")
    assert done.returncode == 2
    assert "needs Python 3.11 or newer" in done.stderr


def test_a_missing_fabric_weft_is_a_sentence_and_not_a_traceback(
    bundle: Path, tmp_path: Path
) -> None:
    """It is not in the bundle by design, so its absence is a thing to explain.

    Run against an unpacked copy, not this checkout: here the library *is* a
    sibling, which is exactly the arrangement the next test is about.
    """
    python = _without_fabric_weft()
    target = tmp_path / "netmapper"
    _unpack(bundle, target)
    done = subprocess.run(
        [python, str(target / "netmapper"), "--version"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(target),
    )
    assert done.returncode == 2
    assert "needs fabric-weft" in done.stderr
    assert "bundle of its own" in done.stderr
    assert "Traceback" not in done.stderr


def _without_fabric_weft() -> str:
    """An interpreter new enough for netmapper that cannot import fabric-weft."""
    for candidate in ("python3", "python3.13", "python3.12", "python3.11"):
        probe = subprocess.run(
            [
                candidate,
                "-c",
                "import importlib.util,sys;"
                "sys.exit(0 if sys.version_info >= (3, 11)"
                " and importlib.util.find_spec('fabric_weft') is None else 1)",
            ],
            capture_output=True,
            check=False,
        )
        if probe.returncode == 0:
            return candidate
    pytest.skip("every interpreter here has fabric-weft installed")


def test_the_launcher_finds_the_library_unpacked_beside_it(bundle: Path, tmp_path: Path) -> None:
    """The workflow this bundle is for: two bundles, two folders, no install.

    fabric-weft's own bundle unpacks to `fabric-engine-parser/` next to ours, so
    the launcher looks there - appended to the path, never ahead of an installed
    copy, because that is the one the host's own tooling knows about.
    """
    python = _without_fabric_weft()
    target = tmp_path / "netmapper"
    _unpack(bundle, target)
    beside = tmp_path / "fabric-engine-parser" / "src" / "fabric_weft"
    source = importlib.util.find_spec("fabric_weft")
    assert source is not None
    assert source.origin
    _copy_tree(Path(source.origin).parent, beside)

    done = subprocess.run(
        [python, str(target / "netmapper"), "--version"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(target),
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout.startswith("netmapper ")


def _copy_tree(source: Path, into: Path) -> None:
    for path in source.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts:
            destination = into / path.relative_to(source)
            destination.parent.mkdir(parents=True, exist_ok=True)
            destination.write_bytes(path.read_bytes())


def test_python_dash_m_netmapper_works_from_a_checkout() -> None:
    """The other way in, for a copy that is on the path already."""
    done = subprocess.run(
        [sys.executable, "-m", "netmapper", "--version"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert done.returncode == 0
    assert done.stdout.startswith("netmapper ")
