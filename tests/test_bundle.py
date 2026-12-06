"""The jump-host bundle: one file, built from a checkout, reproducible.

Two properties are worth a test, and they are the two that make a bundle
trustworthy rather than merely convenient: it runs on its own, and the same
source produces the same bytes - so "is this the bundle we tested?" is a
question `cmp` can answer.
"""

from __future__ import annotations

import importlib.util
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
    try:
        builder.fabric_weft()
    except SystemExit:
        pytest.skip("fabric-weft is not a sibling checkout here")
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


def test_the_bundle_carries_the_parser_and_the_oui_table(built: Path) -> None:
    """fabric-weft travels with it (stdlib only), and so does the offline vendor list."""
    names = zipfile.ZipFile(built).namelist()
    assert "netmapper/cli.py" in names
    assert any(name.startswith("fabric_weft/") for name in names)
    assert "netmapper/data/oui.tsv" in names


def test_two_builds_are_the_same_file(built: Path, tmp_path: Path) -> None:
    again = _builder().build(tmp_path / "again.pyz")
    assert again.read_bytes() == built.read_bytes()
