"""The jump-host bundle: one file, built from a checkout, reproducible.

Two properties are worth a test, and they are the two that make a bundle
trustworthy rather than merely convenient: it runs on its own, and the same
source produces the same bytes - so "is this the bundle we tested?" is a
question `cmp` can answer.
"""

from __future__ import annotations

import base64
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import types
import zipfile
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
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    builder = _builder()
    for package in builder.LIBRARIES:
        try:
            builder.library(package)
        except SystemExit:
            pytest.skip(f"{package} is not available in this checkout")
    out: Path = builder.build(tmp_path_factory.mktemp("bundle") / "netmapper.pyz")
    return out


def test_the_bundle_runs_on_its_own(built: Path) -> None:
    """No install, no path setting: `python netmapper.pyz` is the whole deployment."""
    done = subprocess.run(
        [sys.executable, str(built), "--version"],
        capture_output=True,
        text=True,
        check=False,
        cwd=str(built.parent),
    )
    assert done.returncode == 0
    assert done.stdout.startswith("netmapper ")


def test_the_bundle_carries_the_library_and_the_oui_table(built: Path) -> None:
    """The parsers and the session layer travel with it, and so does the vendor list.

    Both halves of fabric-weft are standard library at their core, which is what
    makes a one-file delivery possible at all; netmiko and paramiko are the jump
    host's own (0024).
    """
    names = zipfile.ZipFile(built).namelist()
    assert "netmapper/cli.py" in names
    assert any(name.startswith("fabric_weft/") for name in names)
    assert any(name.startswith("fabric_weft/session/") for name in names)
    assert "netmapper/data/oui.tsv" in names
    assert not any(name.startswith(("netmiko/", "paramiko/")) for name in names)


def test_two_builds_are_the_same_file(built: Path, tmp_path: Path) -> None:
    again = _builder().build(tmp_path / "again.pyz")
    assert again.read_bytes() == built.read_bytes()


def test_an_old_python_gets_a_sentence_and_not_a_traceback(built: Path) -> None:
    """A jump host where `python3` is 3.9 is the normal case, not the odd one.

    The check lives in the zipapp's entry point because that is the only file
    an interpreter that old can still parse before our own imports fail.
    """
    entry = zipfile.ZipFile(built).read("__main__.py").decode()
    assert "MINIMUM = (3, 11)" in entry
    assert entry.index("sys.exit(2)") < entry.index("from netmapper.cli import main")


def test_python_dash_m_netmapper_works_from_a_checkout() -> None:
    """The other way in: a copied folder with no entry point on the PATH.

    Not everything on a jump host can be `pip install`ed, so `python -m
    netmapper` has to be a real way to start it rather than an import error -
    which is what a package without a `__main__` gives you.
    """
    done = subprocess.run(
        [sys.executable, "-m", "netmapper", "--version"],
        capture_output=True,
        text=True,
        check=False,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
    )
    assert done.returncode == 0
    assert done.stdout.startswith("netmapper ")


# ------------------------------------------------------------ the mailable form


@pytest.fixture(scope="module")
def letter(built: Path, tmp_path_factory: pytest.TempPathFactory) -> Path:
    """The self-extracting `.py`, built from the same zipapp the other tests use."""
    out = tmp_path_factory.mktemp("mail") / "netmapper-bundle-test.py"
    assert _builder().write_mailable(built, out, force=False) == 0
    return out


def test_the_mailable_bundle_is_plain_ascii(letter: Path) -> None:
    """The whole point: a zip is what a mail gateway strips, and text is not."""
    raw = letter.read_bytes()
    assert raw.decode("ascii")  # raises if anything in it is not ASCII
    assert raw.startswith(b"#!/usr/bin/env python3\n")
    assert b"\r" not in raw


def test_the_mailable_bundle_carries_the_zipapp_unchanged(letter: Path, built: Path) -> None:
    """Two deliveries of one artifact, or the checksum means nothing."""
    payload = letter.read_text().split('PAYLOAD = """')[1].split('"""')[0]
    assert base64.b64decode("".join(payload.split())) == built.read_bytes()
    recorded = re.search(r'^SHA256 = "([0-9a-f]+)"', letter.read_text(), re.MULTILINE)
    assert recorded is not None
    assert recorded.group(1) == hashlib.sha256(built.read_bytes()).hexdigest()


def test_the_extractor_writes_the_bundle_and_says_what_is_next(
    letter: Path, built: Path, tmp_path: Path
) -> None:
    """End to end, the way the far side runs it: unpack, then it is the zipapp."""
    done = subprocess.run(
        [sys.executable, str(letter), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "netmapper.pyz").read_bytes() == built.read_bytes()
    assert "plan <seed>" in done.stdout


def test_extracting_twice_changes_nothing(letter: Path, tmp_path: Path) -> None:
    for _ in range(2):
        done = subprocess.run(
            [sys.executable, str(letter), str(tmp_path)],
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0
    assert "unchanged" in done.stdout


def test_a_mangled_bundle_is_refused_rather_than_written(letter: Path, tmp_path: Path) -> None:
    """A mail client that reflowed the text must not produce a half-right tool."""
    text = letter.read_text()
    at = text.index('PAYLOAD = """') + 400
    damaged = tmp_path / "damaged.py"
    damaged.write_text(text[:at] + ("A" if text[at] != "A" else "B") + text[at + 1 :])

    done = subprocess.run(
        [sys.executable, str(damaged), str(tmp_path)],
        capture_output=True,
        text=True,
        check=False,
    )
    assert done.returncode != 0
    assert "damaged" in done.stderr
    assert not (tmp_path / "netmapper.pyz").exists()


def test_two_different_builds_may_not_share_one_name(letter: Path, tmp_path: Path) -> None:
    """A version in the file name is only a promise if building cannot break it."""
    builder = _builder()
    other = tmp_path / "other.pyz"
    other.write_bytes(b"not the same bundle at all")
    assert builder.write_mailable(other, letter, force=False) == 1
    assert builder.write_mailable(other, letter, force=True) == 0


def test_the_mailable_bundle_is_the_same_bytes_every_time(built: Path, tmp_path: Path) -> None:
    """No build time in it, so `cmp` answers "is this the one we tested?" (0019)."""
    builder = _builder()
    first, second = tmp_path / "a.py", tmp_path / "b.py"
    builder.write_mailable(built, first, force=False)
    builder.write_mailable(built, second, force=False)
    assert first.read_text() == second.read_text().replace("b.py", "a.py")
