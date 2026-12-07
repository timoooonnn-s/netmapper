"""Where a run is kept: one directory per run, holding `run.json` and whatever
was rendered from it.

Rendered files carry the site and the timestamp in their own names, because they
get copied out one at a time onto a share and have to survive landing in a
folder next to five other plans (decision 0019).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .model import Plan, plan_from_jsonable, plan_to_jsonable

RUN_ID_FORMAT = "%Y-%m-%dT%H-%M-%S"
UNSAFE_IN_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class StoreError(Exception):
    pass


def new_run_id(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC).astimezone()).strftime(RUN_ID_FORMAT)


def _carries_routes(plan: Plan) -> bool:
    """True when any VRF in the plan kept its prefixes (0027)."""
    return any(vrf.routes for device in plan.devices.values() for vrf in device.vrfs)


def safe_name(raw: str, fallback: str = "all") -> str:
    """A site name that is safe in a file name on Windows and on a share."""
    cleaned = UNSAFE_IN_NAME.sub("-", raw.strip()).strip("-.")
    return cleaned.lower() or fallback


class RunStore:
    def __init__(self, base: str | Path = "plans") -> None:
        self.base = Path(base)

    def run_dir(self, run_id: str) -> Path:
        return self.base / run_id

    def next_run_id(self, now: datetime | None = None) -> str:
        """A run id no stored run is using yet.

        Run ids are a timestamp to the second, and two runs inside one second is
        not a thing to rule out - two seeds audited back to back by a script,
        two labs in one test. The second one must not land on top of the first,
        because the first is what the next drift compares against (0014).
        """
        base = new_run_id(now)
        if not self.run_dir(base).exists():
            return base
        suffix = 2
        while self.run_dir(f"{base}-{suffix}").exists():
            suffix += 1
        return f"{base}-{suffix}"

    def save(self, plan: Plan) -> Path:
        """Write the snapshot. Indented, unless it is one of the verbose ones.

        `indent=2` is there so a person can open a snapshot and read it, and it
        costs little on the default one - 1.24 MB at estate size against 0.66 MB
        of data. On a run that kept every prefix (0027) the same indenting is
        roughly three times the size - 45 MB against 15 MB at a thousand
        prefixes a VRF - and nobody reads that by eye anyway. So the verbose
        form is written compact, and `test_scale` pins both numbers.
        """
        directory = self.run_dir(plan.run.run_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "run.json"
        document = plan_to_jsonable(plan)
        if _carries_routes(plan):
            path.write_text(json.dumps(document, separators=(",", ":")) + "\n")
        else:
            path.write_text(json.dumps(document, indent=2) + "\n")
        return directory

    def list_runs(self) -> list[str]:
        if not self.base.is_dir():
            return []
        return sorted(p.name for p in self.base.iterdir() if (p / "run.json").is_file())

    def resolve(self, reference: str = "latest") -> str:
        runs = self.list_runs()
        if not runs:
            raise StoreError(f"no runs under {self.base} - make a plan first")
        if reference in ("", "latest"):
            return runs[-1]
        if reference in runs:
            return reference
        if reference == "previous":
            if len(runs) < 2:
                raise StoreError("only one run so far - nothing to compare against")
            return runs[-2]
        matches = [r for r in runs if r.startswith(reference)]
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise StoreError(f"no run matches {reference!r}. Have: {', '.join(runs)}")
        raise StoreError(f"{reference!r} matches {len(matches)} runs: {', '.join(matches)}")

    def load(self, reference: str = "latest") -> Plan:
        path = self.run_dir(self.resolve(reference)) / "run.json"
        try:
            raw = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise StoreError(f"cannot read {path}: {exc}") from exc
        return plan_from_jsonable(raw)

    def previous_to(self, run_id: str) -> Plan | None:
        """The run immediately before this one, for drift. None if it is the first."""
        runs = self.list_runs()
        earlier = [r for r in runs if r < run_id]
        return self.load(earlier[-1]) if earlier else None

    def artifact_path(
        self, plan: Plan, site: str, suffix: str, out_dir: Path | None = None
    ) -> Path:
        """`plan-<site>-<run id>.<suffix>`, in the run directory unless told otherwise."""
        directory = out_dir or self.run_dir(plan.run.run_id)
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"plan-{safe_name(site)}-{plan.run.run_id}.{suffix}"
