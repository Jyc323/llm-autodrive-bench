"""Bundle the results of every run into one zip for a GitHub Release, so anyone can check every number.

    python scripts/package_results.py                 # -> results/llm-autodrive-bench-results-v1.zip
    python scripts/package_results.py --name v1.1

What goes in:
  runs/<run_id>/outcome.json, runs/<run_id>/trace.jsonl   every counted run (results/failed/ is left out)
  leaderboard.md, summary.csv, main_ranking.json, red_light_audit.md, probe_*.json, cost_ledger.csv (if present)
  README.md                                              what the files contain
Not included: videos, camera frames, CARLA recordings (large; re-create them with scripts/replay_render.py).
Any embedded image data and absolute local paths are stripped before writing.
"""

import argparse
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RES = ROOT / "results"
TOP = ["leaderboard.md", "summary.csv", "main_ranking.json", "red_light_audit.md", "cost_ledger.csv"]
PATH_RE = re.compile(r"([A-Za-z]:[\\/]|/(home|Users|mnt)/)[^\s\"']*")

README = """# LLM AutoDrive Bench: raw results ({name})

One folder per run under runs/. The folder name is <time>_<model>_<scenario>_s<seed>_<clock>_<id>.

- outcome.json: the result of the run: label (model), scenario, seed, clock (turn | realtime), track (vision | text),
  control (assist | manual), score (AutoDrive Score 0-100), progress (0-1), finished, end_reason, collisions (time and
  what was hit), red_lights and red_light_events, lane_invasions, sim_time_s, turns, prompt/completion tokens,
  cost_usd. Runs re-scored by the red-light audit keep the old values as score_v1 / red_lights_v1.
- trace.jsonl: one JSON object per line, in order; sim_t is simulator time in seconds. kind = "start" and "route"
  (setup), "model" (one model turn: latency, tokens, cost), "tool" (a tool call: name, args including the model's
  stated reason, result, and debug: route position, speed, traffic light), "workaround" (provider workaround used),
  "end" (the outcome).

leaderboard.md / summary.csv / main_ranking.json are produced from these files by `python -m autodrive leaderboard`.
red_light_audit.md explains the red-light re-check (scripts/audit_red_lights.py).
Code, method and scenarios: https://github.com/Jyc323/llm-autodrive-bench
"""


def scrub(obj):
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [scrub(v) for v in obj]
    if isinstance(obj, str):
        if obj.startswith("data:image"):
            return "[image removed]"
        return PATH_RE.sub(lambda m: Path(m.group(0).replace("\\", "/")).name, obj)
    return obj


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--name", default="v1")
    a = ap.parse_args()
    runs = sorted(p.parent for p in (RES / "runs").glob("*/outcome.json"))
    if not runs:
        sys.exit("no runs under results/runs")
    dst = RES / f"llm-autodrive-bench-results-{a.name}.zip"
    n = 0
    with zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("README.md", README.format(name=a.name))
        for run in runs:
            out = scrub(json.loads((run / "outcome.json").read_text()))
            z.writestr(f"runs/{run.name}/outcome.json", json.dumps(out, indent=2))
            tr = run / "trace.jsonl"
            if tr.exists():
                lines = [json.dumps(scrub(json.loads(line))) for line in tr.read_text().splitlines() if line.strip()]
                z.writestr(f"runs/{run.name}/trace.jsonl", "\n".join(lines) + "\n")
            n += 1
        for name in TOP:
            if (RES / name).exists():
                z.write(RES / name, name)
        for p in sorted(RES.glob("probe_*.json")):
            z.writestr(p.name, json.dumps(scrub(json.loads(p.read_text())), indent=2))
    print(f"Wrote {dst} ({n} runs, {dst.stat().st_size / 1e6:.1f} MB)")


if __name__ == "__main__":
    main()
