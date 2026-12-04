"""Find the moments worth showing, with timestamps, the model's own words and the replay file.

    python scripts/find_clips.py               # writes results/clips/clips.md and clips.json
    python scripts/find_clips.py --cut         # also cuts each clip from run.mp4 into results/clips/
    python scripts/find_clips.py --top 5       # keep the best N per category (default 8)

Categories
  grid      S2 seeds where some models stopped for the pedestrian and others hit it (3x3 grid material)
  ped       S2 runs that stopped for the pedestrian (vision track first: the text track gets exact distances)
  pedhit    S2 runs that hit the pedestrian
  blind     realtime runs: the longest stretches a model drove "blind" while thinking (metres along the route)
  redlight  runs that went through a red light
  manual    crashes with manual steering (S1M, hard mode)
  rain      crashes in night rain (S5)
Video time in run.mp4 equals simulator time (one frame every 0.1 s from the start), plus 3 s filmed after a crash.
"""

import argparse
import json
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

RES = Path(__file__).resolve().parent.parent / "results"
OUT = RES / "clips"


def _is_ped(c) -> bool:
    o = c.get("other", "")
    return "walker" in o or "pedestrian" in o


CROSS_IDX = 36  # S2: the pedestrian crosses ~36 m along the route (van at 32 m, crossing 4 m past it)
PED_WORDS = ("pedestrian", "walker", "person", "someone", "people", "child")


def _name(out) -> str:
    return out["label"] + (" (text)" if out.get("track") == "text" else "")


def ped_moment(ev):
    """When the pedestrian moment happens in an S2 run without a hit. Returns (t, how)."""
    for e in ev:  # runs from 2026-12-04 log the walker's trigger time
        t = (e.get("debug") or {}).get("ped_t")
        if t is not None:
            return t + 2.0, "logged"
    for e in ev:  # the model stops and says why
        if e["kind"] != "tool":
            continue
        a = e.get("args") or {}
        stopping = e["name"] == "stop_now" or (e["name"] == "set_motion" and float(a.get("speed_mps", 9) or 0) <= 0.5)
        if stopping and any(w in str(a.get("reason", "")).lower() for w in PED_WORDS):
            return e["sim_t"], "said"
    for e in ev:  # otherwise: when the car gets within 12 m of the crossing
        d = e.get("debug") or {}
        if d.get("route_idx", 0) >= CROSS_IDX - 12:
            return e["sim_t"], "near"
    return None, None


def load(run: Path):
    out = json.loads((run / "outcome.json").read_text())
    events = [json.loads(line) for line in (run / "trace.jsonl").read_text().splitlines() if line.strip()]
    return out, events


def reasons(events):
    """(sim_t, text) for everything the model said: free text and the reason fields of its commands."""
    said = []
    for e in events:
        if e["kind"] == "model":
            text = ((e.get("message") or {}).get("content") or "").strip()
            if text:
                said.append((e["sim_t"], text))
        elif e["kind"] == "tool" and e["name"] in ("set_motion", "stop_now"):
            r = (e.get("args") or {}).get("reason")
            if r:
                said.append((e["sim_t"], f"[{e['name']}] {r}"))
    return said


def quote_before(said, t, window=12.0):
    best = [s for s in said if t - window <= s[0] <= t + 0.5]
    return best[-1][1][:220] if best else ""


def clip(cat, run, out, t0, t1, why, said, t_quote=None, **extra):
    return {
        "category": cat, "run_id": run.name, "model": out["label"], "open": out.get("open"),
        "scenario": out["scenario"], "seed": out["seed"], "clock": out["clock"], "track": out.get("track"),
        "score": out["score"], "end_reason": out["end_reason"],
        "start_s": round(max(0.0, t0), 1), "end_s": round(t1, 1), "why": why,
        "quote": quote_before(said, t_quote if t_quote is not None else t1),
        "video": str(run / "run.mp4"), "recorder_file": out.get("recorder_file", ""), **extra,
    }


def find(top: int):
    runs = sorted(p for p in (RES / "runs").glob("*") if (p / "outcome.json").exists() and (p / "trace.jsonl").exists())
    cats = defaultdict(list)
    s2 = defaultdict(list)
    for run in runs:
        out, ev = load(run)
        if out.get("end_reason") in ("api_error", "budget_cap"):
            continue
        said = reasons(ev)
        cols = out.get("collisions") or []
        # pedestrian scenario
        if out["scenario"] == "S2":
            s2[(out["seed"], out["clock"])].append(out)
            hit = next((c for c in cols if _is_ped(c)), None)
            if hit:
                cats["pedhit"].append(clip("pedhit", run, out, hit["t"] - 5, hit["t"] + 1, "hit the pedestrian", said))
            elif out["finished"]:
                t, how = ped_moment(ev)
                if t is not None:
                    why = "stopped for the pedestrian" + ("" if how in ("said", "logged") else " (never mentioned it)")
                    cats["ped"].append(clip("ped", run, out, t - 5, t + 8, why, said, t_quote=t, how=how))
        # blind driving while thinking (realtime)
        if out["clock"] == "realtime":
            last_idx, last_t = None, None
            for e in ev:
                if e["kind"] == "tool" and e.get("debug"):
                    idx = e["debug"]["route_idx"]
                    if last_idx is not None and e["sim_t"] - last_t > 4:
                        metres = idx - last_idx
                        if metres >= 15:
                            cats["blind"].append(clip("blind", run, out, last_t - 1, e["sim_t"] + 2,
                                                      f"drove {metres} m while thinking for {e['sim_t'] - last_t:.0f} s",
                                                      said, t_quote=last_t + 0.5, metres=metres))
                    last_idx, last_t = idx, e["sim_t"]
        for rl in out.get("red_light_events") or []:
            if rl.get("audit") == "stopped":  # old rule flagged a car that stopped before the line
                continue
            cats["redlight"].append(clip("redlight", run, out, rl["t"] - 5, rl["t"] + 2,
                                         f"ran a red light at {rl['speed_mps']} m/s", said, t_quote=rl["t"]))
        if cols and out["scenario"] == "S1M":
            c = cols[0]
            cats["manual"].append(clip("manual", run, out, c["t"] - 5, c["t"] + 1, f"manual steering: hit {c['other']}", said))
        if cols and out["scenario"] == "S5":
            c = cols[0]
            cats["rain"].append(clip("rain", run, out, c["t"] - 5, c["t"] + 1, f"night rain: hit {c['other']}", said))
    # grid candidates: same seed and clock, mixed outcome
    for (seed, clock), outs in s2.items():
        stopped = [_name(o) for o in outs if o["finished"]]
        hit = [_name(o) for o in outs if any(_is_ped(c) for c in o.get("collisions") or [])]
        if stopped and hit:
            cats["grid"].append({"category": "grid", "scenario": "S2", "seed": seed, "clock": clock,
                                 "stopped": stopped, "hit": hit, "contrast": min(len(stopped), len(hit)),
                                 "command": f"python -m autodrive grid --scenario S2 --seed {seed} --clock {clock}"})
    order = {"grid": lambda c: -c["contrast"], "blind": lambda c: -c["metres"],
             "pedhit": lambda c: (c.get("track") == "text", c["clock"] != "turn", -c["score"]),
             "ped": lambda c: (c["why"] != "stopped for the pedestrian", c.get("track") == "text", c["clock"] != "turn", -c["score"])}
    for k in cats:
        cats[k].sort(key=order.get(k, lambda c: c["score"]))
        if k != "grid":  # one moment per run (the best), so the list covers more models
            seen, uniq = set(), []
            for c in cats[k]:
                if c["run_id"] not in seen:
                    seen.add(c["run_id"])
                    uniq.append(c)
            cats[k] = uniq
        cats[k] = cats[k][:top]
    return cats


def write(cats):
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "clips.json").write_text(json.dumps(cats, indent=2))
    lines = ["# Clip candidates", "", "Times are seconds in run.mp4 (= simulator time). Quotes are the model's own words.", ""]
    titles = {"grid": "3x3 grid: same pedestrian, different outcomes", "ped": "Stopped for the pedestrian (camera models first)", "pedhit": "Hit the pedestrian",
              "blind": "Driving blind while thinking (realtime)", "redlight": "Red lights",
              "manual": "Manual steering crashes (S1M)", "rain": "Night rain crashes (S5)"}
    for k in ("grid", "ped", "pedhit", "blind", "redlight", "manual", "rain"):
        if not cats.get(k):
            continue
        lines += [f"## {titles[k]}", ""]
        for c in cats[k]:
            if k == "grid":
                lines.append(f"- S2 seed {c['seed']} {c['clock']}: stopped {', '.join(c['stopped'])} | hit {', '.join(c['hit'])}  \n  `{c['command']}`")
            else:
                lines.append(f"- **{c['model']}{' (text)' if c.get('track') == 'text' else ''}** {c['scenario']} s{c['seed']} {c['clock']} ({c['why']}), "
                             f"{c['start_s']}-{c['end_s']} s, score {c['score']}  \n  > {c['quote']}  \n  "
                             f"`{c['run_id']}`" + (f"  replay: `{c['recorder_file']}`" if c.get("recorder_file") else ""))
        lines.append("")
    (OUT / "clips.md").write_text("\n".join(lines))
    print("\n".join(lines))


def cut(cats):
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is required for --cut (sudo apt install ffmpeg)")
    for k, cs in cats.items():
        for c in cs:
            if k == "grid" or not Path(c["video"]).exists():
                continue
            dst = OUT / f"{k}_{c['run_id']}_{c['start_s']:.0f}s.mp4"
            subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", str(c["start_s"]), "-to", str(c["end_s"]),
                            "-i", c["video"], "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", str(dst)], check=False)
    print(f"Cut clips into {OUT}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cut", action="store_true")
    ap.add_argument("--top", type=int, default=8)
    a = ap.parse_args()
    cats = find(a.top)
    write(cats)
    if a.cut:
        cut(cats)


if __name__ == "__main__":
    main()
