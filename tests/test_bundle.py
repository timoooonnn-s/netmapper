"""The jump-host bundle: one file, built from a checkout, reproducible.

Two properties are worth a test, and they are the two that make a bundle
trustworthy rather than merely convenient: it runs on its own, and the same
source produces the same bytes - so "is this the bundle we tested?" is a
question `cmp` can answer.
"""

from __future__ import annotations

import importlib.util
import os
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
