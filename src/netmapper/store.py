"""Where a run is kept: one directory per run, holding `run.json` and whatever
was rendered from it.

Rendered files carry the site and the timestamp in their own names, because they
get copied out one at a time onto a share and have to survive landing in a
folder next to five other plans (decision 0019).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .model import Plan, RunInfo, plan_from_jsonable, plan_to_jsonable, run_from_jsonable

RUN_ID_FORMAT = "%Y-%m-%dT%H-%M-%S"
UNSAFE_IN_NAME = re.compile(r"[^A-Za-z0-9._-]+")


class StoreError(Exception):
    pass


@dataclass(frozen=True)
class Baseline:
    """Which stored run `drift` should compare against, and what it passed over.

    The skipped list is the point of this class. A baseline chosen silently is
    a baseline nobody can check, and both ways the choice goes wrong look the
    same from the outside - like an enormous amount of drift rather than like a
    mistake. One run did not finish, so half the estate is "missing"; or one
    run asked a different question, so a single-switch look compared against a
    sweep reports the whole network vanishing.

    So the choice is reported with the answer, always, including when nothing
    was skipped.
    """

    plan: Plan | None = None
    skipped: tuple[tuple[str, str], ...] = ()  # (run id, why it was not used)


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

    def load_info(self, run_id: str) -> RunInfo:
        """One run's own record, without rebuilding its devices.

        `baseline_for` may have to look past several runs to find a usable one,
        and a snapshot is a megabyte or more of devices that none of that
        needs - so this parses the file and builds the run block alone.
        """
        path = self.run_dir(run_id) / "run.json"
        try:
            raw = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise StoreError(f"cannot read {path}: {exc}") from exc
        return run_from_jsonable(raw)

    def baseline_for(self, current: Plan) -> Baseline:
        """The newest earlier run that drift may honestly compare against.

        Not simply the previous run, which is what this used to be and which is
        a trap once anything but a person starts making runs. Two kinds of
        stored run are no use as a baseline:

        *One that did not finish.* Its plan is marked incomplete and says so
        (0036), but a diff against it reports every device it never reached as
        having vanished, and then as having come back the next night.

        *One that asked a different question.* A manual look at one switch and
        a nightly sweep of the estate are both correct plans; comparing them is
        not a comparison. `RunInfo.comparable_to` is where that is decided.

        Both are skipped rather than refused, and what was skipped comes back
        with the answer so the report can say so.
        """
        skipped: list[tuple[str, str]] = []
        earlier = [run for run in self.list_runs() if run < current.run.run_id]
        for run_id in reversed(earlier):
            try:
                info = self.load_info(run_id)
            except StoreError as problem:
                skipped.append((run_id, str(problem)))
                continue
            if not info.complete:
                skipped.append((run_id, f"it did not finish: {info.stopped}"))
                continue
            why = current.run.comparable_to(info)
            if why:
                skipped.append((run_id, why))
                continue
            return Baseline(plan=self.load(run_id), skipped=tuple(skipped))
        return Baseline(plan=None, skipped=tuple(skipped))

    def artifact_path(
        self, plan: Plan, site: str, suffix: str, out_dir: Path | None = None
    ) -> Path:
        """`plan-<site>-<run id>.<suffix>`, in the run directory unless told otherwise."""
        directory = out_dir or self.run_dir(plan.run.run_id)
        directory.mkdir(parents=True, exist_ok=True)
        return directory / f"plan-{safe_name(site)}-{plan.run.run_id}.{suffix}"
