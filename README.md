# LLM AutoDrive Bench

**Can a chat model drive?** General-purpose LLMs and VLMs drive a car in CARLA
through the same three tools DrivingBench uses on a real car: `observe`, `set_motion`, `stop_now`.
Every model goes through one OpenAI-compatible endpoint (GMI Cloud), with the same prompt, tools and limits.

> Status: work in progress (phase 0/1). Numbers will appear here after the runs. Nothing below is a result yet.

What is different from DrivingBench (which tests a few frontier models in a parking lot, on a real car and in its own simulator):
- **Open-weight and Chinese models** next to closed ones, 15+ in total.
- **Road scenarios a real car can't safely test:** a pedestrian steps out from behind a van, a light turns red, night and heavy rain.
- **Smart vs fast:** every scenario runs under two clocks. *Turn* pauses the world while the model thinks; *realtime* lets the car keep going for as long as the model takes. The gap between the two is what latency costs.
- **Cost per finished route** and latency per step for every model.
- **Decisions, not just steering:** road scenarios use lane-keeping assist so models are judged on what to do
  (stop for the pedestrian? go on yellow? which way at the junction?). A manual-steering hard mode (S1M) shows the gap.
- **Eyes vs no eyes:** a text-only track (a structured description of the scene) for models without vision.

## Layout
```
autodrive/contract.py        the three tools (DrivingBench-compatible) and their limits
autodrive/runner.py          one episode: model <-> tools <-> simulator, two clocks, trace, video
autodrive/sim/carla_sim.py   CARLA backend (sync mode, recorder, metrics)
autodrive/sim/fake.py        tiny 2D simulator for rehearsals without CARLA
autodrive/scenarios/         S1 urban, S2 pedestrian, S3 red light, S5 night+rain
autodrive/probe.py           phase 0: which models do tools / vision, latency, $/run
autodrive/mcp_server.py      the same tools as an MCP server for chat apps
autodrive/batch.py           plans (configs/plan_*.yaml) within a hard budget
autodrive/leaderboard.py     results/leaderboard.md, summary.csv
autodrive/render/            per-run video with HUD, 3x3 grid
scripts/                     start CARLA on Windows / from WSL, install the client, smoke test
```

## Quick start
```bash
pip install -r requirements.txt
cp .env.example .env              # put GMI_API_KEY in it (never commit it)
python -m autodrive probe         # which models can drive here; ~$0.05 total
python -m autodrive run --sim fake --model Qwen/Qwen3.8-Flash --scenario S2   # rehearsal, no CARLA
```
With CARLA (server on Windows, client in WSL): see [docs/phase0.md](docs/phase0.md).
```bash
python -m autodrive run --model Qwen/Qwen3.8-Flash --scenario S2 --clock realtime
python -m autodrive batch configs/plan_pilot.yaml --dry-run
python -m autodrive leaderboard
python -m autodrive grid --scenario S2 --seed 0 --clock realtime
```

## Credits
Tool interface after [DrivingBench](https://github.com/aditya-ramabadran/drivingbench_harness_v1) (MIT).
Simulator: [CARLA](https://carla.org). Models served by [GMI Cloud](https://gmicloud.ai). See NOTICE.
License: Apache-2.0.
