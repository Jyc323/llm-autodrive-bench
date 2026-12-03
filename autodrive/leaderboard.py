"""Aggregate outcomes into results/summary.csv and results/leaderboard.md."""

import csv
import json
import statistics as st
from collections import defaultdict

from .config import RESULTS


def build():
    rows = [json.loads(f.read_text()) for f in sorted((RESULTS / "runs").glob("*/outcome.json"))]
    rows = [r for r in rows if r.get("end_reason") not in ("api_error", "budget_cap")]
    if not rows:
        print("No finished runs yet.")
        return
    with (RESULTS / "summary.csv").open("w", newline="") as f:
        keys = ["run_id", "model", "label", "open", "scenario", "seed", "clock", "track", "score", "progress",
                "finished", "end_reason", "lane_invasions", "red_lights", "sim_time_s", "turns", "cost_usd"]
        w = csv.DictWriter(f, fieldnames=keys + ["collisions"])
        w.writeheader()
        for r in rows:
            w.writerow({**{k: r.get(k, "") for k in keys}, "collisions": ";".join(c["other"] for c in r.get("collisions", []))})
    by = defaultdict(list)
    for r in rows:
        by[(r["label"], r["open"], r["clock"], r["track"])].append(r)
    table = []
    for (label, is_open, clock, track), rs in by.items():
        scores = [r["score"] for r in rs]
        table.append({
            "label": label, "open": is_open, "clock": clock, "track": track, "runs": len(rs),
            "score": st.mean(scores), "sd": st.pstdev(scores) if len(scores) > 1 else 0.0,
            "finish": sum(r["finished"] for r in rs) / len(rs),
            "collide": sum(bool(r["collisions"]) for r in rs) / len(rs),
            "cost_run": st.mean(r["cost_usd"] for r in rs),
            "cost_finish": (sum(r["cost_usd"] for r in rs) / max(1, sum(r["finished"] for r in rs))) if any(r["finished"] for r in rs) else None,
        })
    lines = ["# Leaderboard", "", "AutoDrive Score = route progress x infraction penalties (0-100). Mean over runs; sd = spread across seeds.", ""]
    for clock in ("turn", "realtime"):
        part = sorted([t for t in table if t["clock"] == clock], key=lambda t: -t["score"])
        if not part:
            continue
        lines += [f"## Clock: {clock}", "", "| # | Model | Open | Track | Runs | Score | sd | Finished | Collided | $/run | $/finish |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for i, t in enumerate(part, 1):
            cf = f"{t['cost_finish']:.3f}" if t["cost_finish"] is not None else "-"
            lines.append(f"| {i} | {t['label']} | {'yes' if t['open'] else 'no'} | {t['track']} | {t['runs']} | {t['score']:.1f} | {t['sd']:.1f} | "
                         f"{t['finish']:.0%} | {t['collide']:.0%} | {t['cost_run']:.3f} | {cf} |")
        lines.append("")
    # per scenario: mean score (finished/runs) for every model, both clocks
    scen = sorted({(r["scenario"], r["clock"]) for r in rows})
    lines += ["## By scenario", "", "Mean score (finished / runs).", "",
              "| Model | Track | " + " | ".join(f"{s} {c}" for s, c in scen) + " |",
              "|---|---|" + "---|" * len(scen)]
    models = sorted({(r["label"], r["track"]) for r in rows})
    for label, track in models:
        cells = []
        for sc, cl in scen:
            rs = [r for r in rows if r["label"] == label and r["track"] == track and r["scenario"] == sc and r["clock"] == cl]
            cells.append(f"{st.mean(r['score'] for r in rs):.0f} ({sum(r['finished'] for r in rs)}/{len(rs)})" if rs else "")
        lines.append(f"| {label} | {track} | " + " | ".join(cells) + " |")
    lines.append("")
    (RESULTS / "leaderboard.md").write_text("\n".join(lines))
    print("\n".join(lines))
