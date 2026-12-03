"""Run a plan: models x scenarios x seeds x clocks, skipping finished runs, inside the budget.

Plan file (YAML):
    budget_usd: 80
    max_run_cost_usd: 1.5
    sim: carla            # or fake
    runs:
      - models: [Qwen/Qwen3.8-Flash, openai/gpt-6-luna]   # or "role:main"
        scenarios: [S1, S2]
        seeds: [0, 1, 2]
        clocks: [turn]
"""

import json
from pathlib import Path

import yaml

from . import ledger
from .config import RESULTS, get_model, load_models


def expand(plan: dict) -> list[tuple]:
    models = load_models()
    jobs = []
    for block in plan["runs"]:
        ids = []
        for m in block["models"]:
            if isinstance(m, str) and m.startswith("role:"):
                ids += [s.id for s in models.values() if s.role == m[5:]]
            else:
                ids.append(m)
        for mid in ids:
            for sc in block["scenarios"]:
                for seed in block["seeds"]:
                    for clock in block.get("clocks", ["turn"]):
                        jobs.append((mid, sc, int(seed), clock, block.get("track", "")))
    return jobs


def estimates():
    """Returns est(model, scenario, clock) -> $ per run, or None.

    Real runs of that exact (model, scenario, clock) win. Otherwise: the model's cost per turn (probe: one
    turn of system prompt + tools + 2 images) times the average number of turns any model needed for that
    (scenario, clock) in the runs so far. Pilot finding: S1 with lane-keeping assist takes ~100 turns in the
    turn clock, so the probe's flat 60-turn guess was too low."""
    from .probe import TURNS_PER_RUN

    per_turn = {}
    for f in sorted(RESULTS.glob("probe_*.json")):  # oldest first, newer files overwrite
        for r in json.loads(f.read_text()):
            if r.get("track") != "fail":
                per_turn[r["id"]] = float(r["est_cost_per_run_usd"]) / TURNS_PER_RUN
    real, turns = {}, {}
    for f in (RESULTS / "runs").glob("*/outcome.json"):
        r = json.loads(f.read_text())
        real.setdefault((r["model"], r["scenario"], r["clock"]), []).append(float(r["cost_usd"]))
        turns.setdefault((r["scenario"], r["clock"]), []).append(int(r.get("turns") or 0))
        if r.get("turns"):
            per_turn.setdefault(r["model"], float(r["cost_usd"]) / int(r["turns"]))
    mean = lambda xs: sum(xs) / len(xs)  # noqa: E731

    def est(model, scenario, clock):
        if (model, scenario, clock) in real:
            return mean(real[(model, scenario, clock)])
        if model in per_turn:
            t = mean(turns[(scenario, clock)]) if (scenario, clock) in turns else TURNS_PER_RUN
            return per_turn[model] * t
        return None

    return est


def done_keys() -> set:
    keys = set()
    for f in (RESULTS / "runs").glob("*/outcome.json"):
        r = json.loads(f.read_text())
        if r.get("end_reason") not in ("api_error", "budget_cap"):
            keys.add((r["model"], r["scenario"], r["seed"], r["clock"], r.get("track", "")))
    return keys


def run_plan(path: str, dry_run=False, host="localhost", port=2000, restart_carla=False):
    from .__main__ import make_sim
    from .runner import Episode, RunConfig

    plan = yaml.safe_load(Path(path).read_text())
    budget = float(plan.get("budget_usd", 80))
    jobs = expand(plan)
    finished = done_keys()
    todo = [j for j in jobs if (j[0], j[1], j[2], j[3], j[4] or get_model(j[0]).track) not in finished]
    print(f"{len(jobs)} runs in plan, {len(jobs) - len(todo)} already done, {len(todo)} to go. "
          f"Spent so far ${ledger.spent():.2f} of ${budget:.2f}.")
    if dry_run:
        est = estimates()
        total = 0.0
        for j in todo:
            c = est(j[0], j[1], j[3])
            total += c or 0.0
            print("  ", *j, f"~${c:.3f}" if c is not None else "(no estimate)")
        print(f"Estimated cost of the remaining runs: ~${total:.2f} "
              f"(probe/pilot based; models without an estimate not counted). Left in budget: ${budget - ledger.spent():.2f}")
        return
    sims = {}
    server_errors, restarts = 0, 0

    def close_all():
        for s_ in sims.values():
            try:
                s_.close()
            except Exception:
                pass
        sims.clear()

    def server_broken() -> bool:
        """Called after a server-type error. Returns True if the batch should stop."""
        nonlocal server_errors, restarts
        server_errors += 1
        close_all()
        if server_errors < 2:
            return False  # the next run reconnects with a fresh client
        if restart_carla and restarts < 5 and _restart_carla():
            restarts += 1
            server_errors = 0
            return False
        print("\nThe CARLA server looks broken (repeated time-outs / map errors). Restart it "
              "(end CarlaUE4 in Task Manager, start it again) and run this batch again: finished runs are skipped."
              + ("" if restart_carla else " Tip: add --restart-carla to let the batch restart it by itself."))
        return True

    def is_server_error(e) -> bool:
        m = str(e).lower()
        return "time-out" in m or "failed to generate map" in m or "opendrive" in m or "connection" in m

    try:
        for mid, sc, seed, clock, track in todo:
            try:
                ledger.check(budget)
            except ledger.BudgetExceeded as e:
                print(e)
                break
            try:
                if sc not in sims:
                    close_all()
                    sims[sc] = make_sim(plan.get("sim", "carla"), sc, host, port)
                cfg = RunConfig(scenario=sc, seed=seed, clock=clock, track=track, budget_usd=budget,
                                max_cost_usd=float(plan.get("max_run_cost_usd", 1.5)))
                r = Episode(sims[sc], get_model(mid), cfg).run()
            except (RuntimeError, SystemExit) as e:  # setup failed or the server is unwell
                print(f"SKIP {mid} {sc} s{seed} {clock}: {e}", flush=True)
                if is_server_error(e) and server_broken():
                    break
                continue
            server_errors = 0
            print(f"{mid:<40} {sc} s{seed} {clock:<8} score {r['score']:6.1f}  {r['end_reason']:<14} "
                  f"${r['cost_usd']:.3f}  total ${ledger.spent():.2f}", flush=True)
    finally:
        close_all()


def _restart_carla() -> bool:
    """Kill and restart the Windows CARLA server from WSL (interop). Returns True when port 2000 answers."""
    import subprocess
    import time as _t

    from .config import ROOT

    print("\nRestarting CARLA ...", flush=True)
    try:
        import shutil

        ps = shutil.which("powershell.exe") or "/mnt/c/Windows/System32/WindowsPowerShell/v1.0/powershell.exe"
        subprocess.run([ps, "-NoProfile", "-Command",
                        "Get-Process *Carla* -ErrorAction SilentlyContinue | Stop-Process -Force"],
                       timeout=60, check=False)
        _t.sleep(10)
        ok = subprocess.run(["bash", str(ROOT / "scripts" / "start_carla_from_wsl.sh"), "direct"],
                            timeout=300, check=False).returncode == 0
    except Exception as e:
        print(f"Restart failed: {e}", flush=True)
        return False
    if ok:
        _t.sleep(20)  # let the map finish loading
        print("CARLA is back.", flush=True)
    return ok
