"""Running cost ledger with a hard budget cap."""

import csv
import time
from pathlib import Path

from .config import RESULTS

LEDGER = RESULTS / "cost_ledger.csv"
FIELDS = ["time", "run_id", "model", "scenario", "seed", "clock", "calls", "prompt_tokens", "completion_tokens", "cost_usd"]


class BudgetExceeded(RuntimeError):
    pass


def spent(path: Path | None = None) -> float:
    path = path or LEDGER
    if not path.exists():
        return 0.0
    with path.open() as f:
        return sum(float(r["cost_usd"] or 0) for r in csv.DictReader(f))


def record(row: dict, path: Path | None = None):
    path = path or LEDGER
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    with path.open("a", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new:
            w.writeheader()
        w.writerow({"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **{k: row.get(k, "") for k in FIELDS if k != "time"}})


def check(budget_usd: float, path: Path | None = None):
    total = spent(path)
    if total >= budget_usd:
        raise BudgetExceeded(f"Budget cap reached: ${total:.2f} spent of ${budget_usd:.2f}")
    return budget_usd - total
