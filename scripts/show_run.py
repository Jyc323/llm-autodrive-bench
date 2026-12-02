"""Print what happened in a run: outcome, then each model turn and tool call in order.

    python scripts/show_run.py              # latest run
    python scripts/show_run.py <run_id>     # a specific run (folder name under results/runs)
"""

import json
import sys
from pathlib import Path

RUNS = Path(__file__).resolve().parent.parent / "results" / "runs"


def main():
    runs = sorted(RUNS.iterdir(), key=lambda p: p.stat().st_mtime)
    run = RUNS / sys.argv[1] if len(sys.argv) > 1 else runs[-1]
    out = json.loads((run / "outcome.json").read_text()) if (run / "outcome.json").exists() else {}
    print(f"== {run.name}")
    for k in ("score", "progress", "end_reason", "collisions", "lane_invasions", "red_lights", "red_light_events", "sim_time_s", "turns", "cost_usd", "distance_to_goal_m"):
        print(f"   {k}: {out.get(k)}")
    for line in (run / "trace.jsonl").read_text().splitlines():
        e = json.loads(line)
        t = f"t={e['sim_t']:6.2f}"
        if e["kind"] == "start":
            print(f"{t} START {e['model']} {e['scenario']} seed {e['seed']} {e['clock']} {e['track']}")
            print(f"         objective: {e['objective']}")
        elif e["kind"] == "model":
            msg = e.get("message") or {}
            text = (msg.get("content") or "").strip().replace("\n", " ")
            print(f"{t} MODEL turn {e['turn']}: {e['latency_s']}s think, world +{e['world_s']}s"
                  + (f", ERROR {e['error']}" if e.get("error") else "") + (f" | {text[:160]}" if text else ""))
        elif e["kind"] == "tool":
            res = e["result"]
            if e["name"] == "observe":
                keep = {k: res.get(k) for k in ("state", "speed_mps", "steering_percent", "remaining_s", "route_hint") if k in res}
                if "scene" in res:
                    keep["scene"] = res["scene"]
                print(f"{t}   observe -> {json.dumps(keep)}")
            else:
                print(f"{t}   {e['name']}({json.dumps(e['args'])}) -> {json.dumps(res)}")
            if e.get("debug"):
                print(f"         [debug] {json.dumps(e['debug'])}")
        elif e["kind"] == "route":
            print(f"ROUTE {e['length_m']} m, hints {e['hints']}")
        elif e["kind"] == "end":
            print(f"{t} END {e['result'].get('end_reason')}")


if __name__ == "__main__":
    main()
