"""Re-check red-light penalties of runs recorded before 2026-12-04, from their traces. No CARLA, no cost.

The old rule counted a red light when the car *entered* a red light's trigger area above 2 m/s. That area covers
the approach to the stop line, so a car braking to a stop before the line could be flagged. This script looks at
what happened after each flagged event (route position and light state are logged at every model turn):

  stopped        the car stood still at the red light after the event, and left only once the light was not red
                 -> false positive: the penalty is removed
  stopped_ran    it stood still, then left the light area while the last sample still showed red -> kept
  ran            it never stood still at the red light -> kept
  unknown        not enough samples -> kept

    python scripts/audit_red_lights.py             # report: results/red_light_audit.md
    python scripts/audit_red_lights.py --apply     # also write corrected scores into each outcome.json
                                                   # (old values kept as score_v1 / red_lights_v1), then rerun
                                                   # `python -m autodrive leaderboard`
"""

import argparse
import json
import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
RES = ROOT / "results"


def samples(run: Path):
    out = []
    for line in (run / "trace.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        d = e.get("debug")
        if d and "route_idx" in d:
            out.append((e["sim_t"], d["route_idx"], d.get("light")))
    return out


def classify(ev, smp):
    after = [s for s in smp if s[0] >= ev["t"] - 0.05]
    if len(after) < 2:
        return "unknown"
    stood = None
    for a, b in zip(after, after[1:]):
        if a[2] == "Red" and b[2] == "Red" and b[1] <= a[1] and b[0] - a[0] >= 0.5:
            stood = b
            break
    if stood is None:
        return "ran"
    rest = [s for s in after if s[0] >= stood[0]]
    for a, b in zip(rest, rest[1:]):
        if a[2] is not None and b[2] is None:  # left the light area between a and b
            return "stopped_ran" if a[2] == "Red" else "stopped"
    return "stopped"  # never left while red (run ended at the light, or still waiting)


def main():
    from autodrive.metrics import autodrive_score

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args()
    rows, verdicts = [], defaultdict(int)
    lines = ["# Red-light audit", "", "| run | model | scen | event t | speed | verdict | score old -> new |",
             "|---|---|---|---|---|---|---|"]
    for f in sorted((RES / "runs").glob("*/outcome.json")):
        o = json.loads(f.read_text())
        if o.get("end_reason") in ("api_error", "budget_cap"):
            continue
        evs = o.get("red_light_events") or []
        if not evs or "red_lights_v1" in o:
            continue
        smp = samples(f.parent)
        kept = 0
        vs = []
        for ev in evs:
            v = classify(ev, smp)
            verdicts[v] += 1
            vs.append(v)
            kept += v != "stopped"
        new = autodrive_score({**o, "red_lights": kept})
        for ev, v in zip(evs, vs):
            lines.append(f"| {f.parent.name} | {o['label']} | {o['scenario']} {o['clock']} | {ev['t']} | {ev['speed_mps']} | "
                         f"{v} | {o['score']} -> {new} |")
        rows.append((f, o, kept, new, vs))
    lines += ["", "Verdicts: " + ", ".join(f"{k} {n}" for k, n in sorted(verdicts.items())), ""]

    # main ranking before / after (turn clock, S1 S2 S3 S5, same rule as autodrive.leaderboard.main_table)
    allrows = [json.loads(f.read_text()) for f in sorted((RES / "runs").glob("*/outcome.json"))]
    allrows = [r for r in allrows if r.get("end_reason") not in ("api_error", "budget_cap")]
    fixed = {o["run_id"]: new for _, o, _, new, _ in rows if "run_id" in o}
    def table(score_of):
        cells = defaultdict(list)
        for r in allrows:
            if r["clock"] == "turn" and r["scenario"] in ("S1", "S2", "S3", "S5"):
                cells[(r["label"], r.get("track"), r["scenario"])].append(score_of(r))
        out = {}
        for (label, track) in {(k[0], k[1]) for k in cells}:
            per = [cells.get((label, track, s)) for s in ("S1", "S2", "S3", "S5")]
            if all(per):
                out[(label, track)] = st.mean(st.mean(p) for p in per)
        return out
    old = table(lambda r: r["score"])
    new = table(lambda r: fixed.get(r.get("run_id"), r["score"]))
    order_new = sorted(new, key=lambda k: -new[k])
    order_old = sorted(old, key=lambda k: -old[k])
    lines += ["## Main ranking, old rule vs corrected", "", "| # | Model | Track | Main old | Main corrected | old # |",
              "|---|---|---|---|---|---|"]
    for i, k in enumerate(order_new, 1):
        lines.append(f"| {i} | {k[0]} | {k[1]} | {old[k]:.1f} | {new[k]:.1f} | {order_old.index(k) + 1} |")
    (RES / "red_light_audit.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    if a.apply:
        for f, o, kept, newscore, vs in rows:
            for ev, v in zip(o["red_light_events"], vs):
                ev["audit"] = v  # find_clips skips events audited as "stopped"
            o["red_lights_v1"], o["score_v1"] = o.get("red_lights", 0), o["score"]
            o["red_lights"], o["score"] = kept, newscore
            o["red_light_rule"] = "audited 2026-12-04 (scripts/audit_red_lights.py)"
            f.write_text(json.dumps(o, indent=2))
        print(f"Updated {len(rows)} outcome.json files. Now run: python -m autodrive leaderboard")


if __name__ == "__main__":
    main()
