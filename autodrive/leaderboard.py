"""Aggregate outcomes into results/summary.csv and results/leaderboard.md."""

import csv
import json
import statistics as st
from collections import defaultdict

from .config import RESULTS


CORE = ("S1", "S2", "S3", "S5")  # lane-keeping assist, turn clock: the main ranking


def main_table(rows) -> list[str]:
    """Main ranking: equal weight per core scenario (turn clock), only models that ran all of them.
    Side columns: S2 under the realtime clock (smart vs fast), S1M (manual steering hard mode), cost."""
    def cell(label, track, sc, clock):
        rs = [r for r in rows if r["label"] == label and r["track"] == track and r["scenario"] == sc and r["clock"] == clock]
        return (st.mean(r["score"] for r in rs), sum(r["finished"] for r in rs), len(rs)) if rs else None

    out = []
    for label, track, is_open in sorted({(r["label"], r["track"], r["open"]) for r in rows}, key=lambda x: (x[0], x[1])):
        core = [cell(label, track, sc, "turn") for sc in CORE]
        if any(c is None for c in core):
            continue
        rs = [r for r in rows if r["label"] == label and r["track"] == track and r["clock"] == "turn" and r["scenario"] in CORE]
        rt, m = cell(label, track, "S2", "realtime"), cell(label, track, "S1M", "turn")
        out.append({"label": label, "track": track, "open": is_open, "score": st.mean(c[0] for c in core),
                    "per": core, "rt": rt, "m": m, "cost": st.mean(r["cost_usd"] for r in rs), "runs": len(rs)})
    if not out:
        return []
    out.sort(key=lambda t: -t["score"])
    lines = ["## Main ranking", "",
             "Lane-keeping assist, turn clock. Score = mean of S1 urban, S2 pedestrian, S3 red light, S5 night rain "
             "(equal weight; each = mean over seeds). Cells: score (finished/runs).", "",
             "| # | Model | Open | Track | Main | S1 | S2 | S3 | S5 | S2 realtime | S1M manual | $/run |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    fmt = lambda c: f"{c[0]:.0f} ({c[1]}/{c[2]})" if c else "-"  # noqa: E731
    for i, t in enumerate(out, 1):
        lines.append(f"| {i} | {t['label']} | {_open_label(t['open'])} | {t['track']} | **{t['score']:.1f}** | "
                     + " | ".join(fmt(c) for c in t["per"]) + f" | {fmt(t['rt'])} | {fmt(t['m'])} | {t['cost']:.3f} |")
    lines.append("")
    import json as _j
    (RESULTS / "main_ranking.json").write_text(_j.dumps(out, indent=2, default=str))
    return lines


def _open_label(v) -> str:
    return "partial" if v == "partial" else ("yes" if v else "no")


def build():
    from .config import load_models

    rows = [json.loads(f.read_text()) for f in sorted((RESULTS / "runs").glob("*/outcome.json"))]
    specs = load_models()
    for r in rows:  # weights status from the current models.yaml (checked list), not the value saved at run time
        if r.get("model") in specs:
            r["open"] = specs[r["model"]].open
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
    lines = ["# Leaderboard", ""]
    lines += main_table(rows)
    lines += ["## All runs by clock", "", "AutoDrive Score = route progress x infraction penalties (0-100). Mean over runs; sd = spread across seeds. "
              "Mixes scenarios and run counts: use the main ranking above for comparisons.", ""]
    for clock in ("turn", "realtime"):
        part = sorted([t for t in table if t["clock"] == clock], key=lambda t: -t["score"])
        if not part:
            continue
        lines += [f"## Clock: {clock}", "", "| # | Model | Open | Track | Runs | Score | sd | Finished | Collided | $/run | $/finish |", "|---|---|---|---|---|---|---|---|---|---|---|"]
        for i, t in enumerate(part, 1):
            cf = f"{t['cost_finish']:.3f}" if t["cost_finish"] is not None else "-"
            lines.append(f"| {i} | {t['label']} | {_open_label(t['open'])} | {t['track']} | {t['runs']} | {t['score']:.1f} | {t['sd']:.1f} | "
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
