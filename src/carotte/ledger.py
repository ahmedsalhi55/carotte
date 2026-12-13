"""Usage ledger: one CSV row per model call (Claude or Ollama).

The ledger is the only source for "calls and tokens per report" numbers.
"""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path


@dataclass
class LedgerRow:
    backend: str
    model: str
    doc_id: str
    page: int | None
    purpose: str
    duration_s: float
    ok: bool
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_tokens: int | None = None
    cache_creation_tokens: int | None = None
    num_turns: int | None = None
    total_cost_usd_reported: float | None = None  # what claude -p reports; not billed on Pro
    error: str = ""
    timestamp: str = ""

    def __post_init__(self) -> None:
        if not self.timestamp:
            self.timestamp = datetime.now(UTC).isoformat(timespec="seconds")


LEDGER_COLUMNS = [f.name for f in fields(LedgerRow)]


def append(row: LedgerRow, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=LEDGER_COLUMNS)
        if new:
            w.writeheader()
        w.writerow(asdict(row))


def read(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))
