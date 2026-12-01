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
        for j in todo:
            print("  ", *j)
        return
    sims = {}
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
            r = Episode(sims[sc], get_model(mid), cfg).run()
            print(f"{mid:<40} {sc} s{seed} {clock:<8} score {r['score']:6.1f}  {r['end_reason']:<14} ${r['cost_usd']:.3f}  total ${ledger.spent():.2f}")
    finally:
        for s in sims.values():
            s.close()
