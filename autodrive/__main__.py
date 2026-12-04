"""Command line.

  python -m autodrive probe [--only Qwen]
  python -m autodrive run --model Qwen/Qwen3.8-Flash --scenario S1 --seed 0 --clock turn [--sim carla|fake]
  python -m autodrive batch configs/plan_pilot.yaml [--dry-run]
  python -m autodrive leaderboard
  python -m autodrive grid --scenario S2 --seed 0 --clock realtime
"""

import argparse
import json
import sys

from .config import get_model


def make_sim(kind: str, scenario: str, host: str, port: int):
    if kind == "fake":
        from .sim.fake import FakeSim

        return FakeSim(scenario)
    from .sim.carla_sim import CarlaSim

    return CarlaSim(scenario, host=host, port=port)


def cmd_run(a):
    from .runner import Episode, RunConfig

    spec = get_model(a.model)
    cfg = RunConfig(scenario=a.scenario, seed=a.seed, clock=a.clock, track=a.track, budget_usd=a.budget,
                    max_cost_usd=a.max_run_cost, video=not a.no_video)
    sim = make_sim(a.sim, a.scenario, a.host, a.port)
    try:
        r = Episode(sim, spec, cfg).run()
    finally:
        sim.close()
    print(json.dumps(r, indent=2))


def main(argv=None):
    ap = argparse.ArgumentParser(prog="autodrive")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("probe", help="probe which models support tools and vision (no simulator needed)")
    p.add_argument("--only", default="")
    p.add_argument("--workers", type=int, default=4)

    r = sub.add_parser("run", help="one episode")
    r.add_argument("--model", required=True)
    r.add_argument("--scenario", default="S1")
    r.add_argument("--seed", type=int, default=0)
    r.add_argument("--clock", choices=["turn", "realtime"], default="turn")
    r.add_argument("--track", choices=["", "vision", "text"], default="")
    r.add_argument("--sim", choices=["carla", "fake"], default="carla")
    r.add_argument("--host", default="localhost")
    r.add_argument("--port", type=int, default=2000)
    r.add_argument("--budget", type=float, default=80.0)
    r.add_argument("--max-run-cost", type=float, default=1.5)
    r.add_argument("--no-video", action="store_true")

    b = sub.add_parser("batch", help="many episodes from a plan file")
    b.add_argument("plan")
    b.add_argument("--dry-run", action="store_true")
    b.add_argument("--host", default="localhost")
    b.add_argument("--port", type=int, default=2000)
    b.add_argument("--restart-carla", action="store_true", help="on a hung server, kill and restart CARLA (WSL + Windows)")

    sub.add_parser("leaderboard", help="aggregate results/runs into results/leaderboard.md and summary.csv")

    g = sub.add_parser("grid", help="3x3 video grid of the same scenario/seed/clock")
    g.add_argument("--scenario", required=True)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--clock", default="turn")
    g.add_argument("--out", default="")

    a = ap.parse_args(argv)
    if a.cmd == "probe":
        from . import probe

        sys.argv = ["probe"] + (["--only", a.only] if a.only else []) + ["--workers", str(a.workers)]
        probe.main()
    elif a.cmd == "run":
        cmd_run(a)
    elif a.cmd == "batch":
        from .batch import run_plan

        run_plan(a.plan, dry_run=a.dry_run, host=a.host, port=a.port, restart_carla=a.restart_carla)
    elif a.cmd == "leaderboard":
        from .leaderboard import build

        build()
    elif a.cmd == "grid":
        from .render.grid import make_grid

        make_grid(a.scenario, a.seed, a.clock, a.out)


if __name__ == "__main__":
    main()
