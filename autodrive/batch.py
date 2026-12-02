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


def run_plan(path: str, dry_run=False, host="localhost", port=2000):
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
    server_errors = 0
    try:
        for mid, sc, seed, clock, track in todo:
            try:
                ledger.check(budget)
            except ledger.BudgetExceeded as e:
                print(e)
                break
            if sc not in sims:
                for s in sims.values():
                    s.close()
                sims = {sc: make_sim(plan.get("sim", "carla"), sc, host, port)}
            cfg = RunConfig(scenario=sc, seed=seed, clock=clock, track=track, budget_usd=budget,
                            max_cost_usd=float(plan.get("max_run_cost_usd", 1.5)))
            try:
                r = Episode(sims[sc], get_model(mid), cfg).run()
            except RuntimeError as e:  # scenario could not be set up: report, skip the rest of this scenario
                print(f"SKIP {mid} {sc} s{seed} {clock}: {e}")
                msg = str(e).lower()
                if "time-out" in msg or "failed to generate map" in msg or "opendrive" in msg:
                    server_errors += 1
                    if server_errors >= 2:
                        print("\nThe CARLA server looks broken (repeated time-outs / map errors). Restart it "
                              "(end CarlaUE4 in Task Manager, then scripts/start_carla_from_wsl.sh direct) and "
                              "run this batch again: finished runs are skipped.")
                        break
                    for s_ in sims.values():  # reconnect once: a fresh client and world handle
                        try:
                            s_.close()
                        except Exception:
                            pass
                    sims = {}
                continue
            server_errors = 0
            print(f"{mid:<40} {sc} s{seed} {clock:<8} score {r['score']:6.1f}  {r['end_reason']:<14} ${r['cost_usd']:.3f}  total ${ledger.spent():.2f}")
    finally:
        for s in sims.values():
            s.close()
