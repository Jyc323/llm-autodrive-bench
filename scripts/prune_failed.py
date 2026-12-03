"""Move runs that are not driving results (the model never answered) to results/failed/, so the batch redoes them.

    python scripts/prune_failed.py            # list them
    python scripts/prune_failed.py --move     # move them
A run counts as failed when it cost nothing and made no progress, or ended with api_error / budget_cap.
"""

import json
import shutil
import sys
from pathlib import Path

RES = Path(__file__).resolve().parent.parent / "results"


def main():
    move = "--move" in sys.argv
    bad = []
    for f in sorted((RES / "runs").glob("*/outcome.json")):
        r = json.loads(f.read_text())
        if r.get("end_reason") in ("api_error", "budget_cap") or (float(r.get("cost_usd", 0)) == 0 and float(r.get("progress", 0)) == 0):
            bad.append((f.parent, r))
    for d, r in bad:
        print(f"{d.name}: {r.get('end_reason')} cost ${r.get('cost_usd')} progress {r.get('progress')}")
    if move and bad:
        (RES / "failed").mkdir(exist_ok=True)
        for d, _ in bad:
            shutil.move(str(d), str(RES / "failed" / d.name))
    print(f"{len(bad)} failed runs" + (" moved to results/failed/" if move else " (add --move to move them)"))


if __name__ == "__main__":
    main()
