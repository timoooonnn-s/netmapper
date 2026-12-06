"""Who made the box, from its MAC address, without asking the internet.

Three things happen here, in order of how much they can be trusted.

1. **Structure.** The second nibble of the first octet says whether an address
   is locally administered or multicast. That is a fact about the address
   itself, needs no table, and is often the whole answer: a locally administered
   address on an access port is a hypervisor, a container bridge or a cluster
   service, not a device somebody can go and look at.
2. **The IEEE registry**, if a copy is configured. Point `oui_file` at the
   `oui.csv` or `oui.txt` that a human downloaded once; the tool never fetches
   it (decision 0014 and the no-outbound-calls rule in DESIGN section 9).
3. **The shipped table**, `data/oui.tsv`. Deliberately short - only prefixes
   worth being confident about. A vendor guessed wrong on a plan is worse than
   an honest blank, so anything not in the table comes back empty.
"""

from __future__ import annotations

import csv
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .model import normalize_mac

SHIPPED_TABLE = Path(__file__).parent / "data" / "oui.tsv"


@dataclass(frozen=True)
class Origin:
    """What can be said about where a MAC address came from."""

    vendor: str = ""
    locally_administered: bool = False
    multicast: bool = False

    @property
    def known(self) -> bool:
        return bool(self.vendor) or self.locally_administered or self.multicast

    def describe(self) -> str:
        if self.multicast:
            return "multicast address (not a device)"
        if self.locally_administered:
            return (
                f"{self.vendor} (locally administered)" if self.vendor else "locally administered"
            )
        return self.vendor


def _first_octet(mac: str) -> int | None:
    normalized = normalize_mac(mac)
    if not normalized:
        return None
    return int(normalized[:2], 16)


@lru_cache(maxsize=1)
def _shipped() -> dict[str, str]:
    return _read_tsv(SHIPPED_TABLE)


def _read_tsv(path: Path) -> dict[str, str]:
    table: dict[str, str] = {}
    try:
        text = path.read_text()
    except OSError:
        return table
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        prefix, _, vendor = line.partition("\t")
        prefix = normalize_mac(prefix + "000000")[:8]
        if prefix and vendor.strip():
            table[prefix] = vendor.strip()
    return table


@lru_cache(maxsize=4)
def _registry(path_text: str) -> dict[str, str]:
    """An IEEE export, in either of the two shapes the IEEE publishes.

    `oui.csv` has a `Assignment,Organization Name` pair per row; `oui.txt` has
    lines like `00-04-96   (hex)\t\tExtreme Networks`. Both are read; a file
    that is neither comes back empty rather than raising, because a plan should
    not fail over a vendor label.
    """
    path = Path(path_text)
    table: dict[str, str] = {}
    try:
        text = path.read_text(errors="replace")
    except OSError:
        return table

    if path.suffix.lower() == ".csv":
        for row in csv.DictReader(text.splitlines()):
            assignment = (row.get("Assignment") or "").strip()
            organisation = (row.get("Organization Name") or "").strip()
            prefix = normalize_mac(assignment + "000000")[:8]
            if prefix and organisation:
                table[prefix] = organisation
        return table

    for line in text.splitlines():
        if "(hex)" not in line:
            continue
        assignment, _, organisation = line.partition("(hex)")
        prefix = normalize_mac(assignment.strip() + "000000")[:8]
        if prefix and organisation.strip():
            table[prefix] = organisation.strip()
    return table


def lookup(mac: str, oui_file: str | Path | None = None) -> Origin:
    """What is known about this address. Never guesses a vendor."""
    octet = _first_octet(mac)
    if octet is None:
        return Origin()
    multicast = bool(octet & 0b1)
    locally_administered = bool(octet & 0b10)

    prefix = normalize_mac(mac)[:8]
    vendor = ""
    if oui_file:
        vendor = _registry(str(oui_file)).get(prefix, "")
    if not vendor:
        vendor = _shipped().get(prefix, "")
    return Origin(vendor=vendor, locally_administered=locally_administered, multicast=multicast)
