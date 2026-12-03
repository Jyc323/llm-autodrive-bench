# LLM AutoDrive Bench

**Can a chat model drive?** General-purpose LLMs and VLMs drive a car in CARLA
through the same three tools DrivingBench uses on a real car: `observe`, `set_motion`, `stop_now`.
Every model goes through one OpenAI-compatible endpoint (GMI Cloud), with the same prompt, tools and limits.

**Results v1 (Dec 2026):** 20 models, 295 runs in CARLA 0.9.16 (Town10HD), about $60 of GMI credits.
Main ranking = mean of four road scenarios, 3 seeds each, lane-keeping assist, turn clock.

| # | Model | Open weights | Input | Main | S1 urban | S2 pedestrian | S3 red light | S5 night rain | S2 realtime | S1M manual steering | $/run |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Gemini 3.8 Flash | no | camera | **81.6** | 87 (3/3) | 72 (2/3) | 79 (3/3) | 88 (3/3) | 49 (1/3) | 32 (0/2) | 0.296 |
| 2 | DeepSeek V4 Flash Vision (exp) | yes | camera | **79.8** | 89 (3/3) | 72 (2/3) | 68 (3/3) | 90 (3/3) | 22 (0/3) | 24 (0/2) | 0.073 |
| 3 | GLM-5.3 | yes | text | **74.3** | 74 (2/3) | 72 (2/3) | 69 (3/3) | 82 (3/3) | 61 (2/3) | 50 (0/2) | 0.374 |
| 4 | Hunyuan 4 | yes | camera | **74.0** | 88 (3/3) | 72 (2/3) | 63 (1/3) | 73 (2/3) | 69 (1/3) | 29 (0/2) | 0.108 |
| 5 | MiMo V2.6 Pro | yes | camera | **71.6** | 89 (3/3) | 47 (1/3) | 79 (3/3) | 71 (2/3) | 23 (0/3) | 21 (0/2) | 0.237 |
| 6 | GPT-6 Luna | no | camera | **71.1** | 79 (2/3) | 71 (2/3) | 62 (2/3) | 72 (2/3) | 35 (0/3) | 18 (0/2) | 0.064 |
| 7 | Qwen3.8-Flash | partial | camera | **68.5** | 89 (3/3) | 23 (0/3) | 89 (3/3) | 74 (2/3) | 48 (1/3) | 16 (0/2) | 0.049 |
| 8 | GPT-6 Sol | no | camera | **67.5** | 78 (3/3) | 23 (0/3) | 98 (3/3) | 71 (2/3) | 23 (0/3) | 22 (0/2) | 0.630 |
| 9 | Qwen3.8-Max | partial | camera | **66.0** | 90 (3/3) | 47 (1/3) | 79 (3/3) | 48 (1/3) | 49 (0/3) | 27 (0/2) | 0.463 |
| 10 | DeepSeek V4 Pro | yes | text | **64.9** | 89 (3/3) | 23 (0/3) | 59 (2/3) | 89 (3/3) | 23 (0/3) | 21 (0/2) | 0.337 |
| 11 | Qwen3.6-Plus | no | camera | **64.0** | 89 (3/3) | 23 (0/3) | 70 (3/3) | 74 (1/3) | 23 (0/3) | 24 (0/2) | 0.080 |
| 12 | Gemma 4 26B | yes | camera | **63.7** | 86 (0/3) | 23 (0/3) | 68 (1/3) | 77 (1/3) | 23 (0/3) | 25 (0/2) | 0.033 |
| 13 | GLM-5.3 Flash | yes | camera | **62.4** | 75 (2/3) | 23 (0/3) | 99 (3/3) | 53 (0/3) | 23 (0/3) | 21 (0/2) | 0.117 |
| 14 | Qwen3.5-397B | yes | camera | **62.0** | 90 (3/3) | 23 (0/3) | 61 (1/3) | 75 (2/3) | 23 (0/3) | 22 (0/2) | 0.180 |
| 15 | MiniMax M3 | yes | camera | **60.1** | 73 (2/3) | 23 (0/3) | 75 (2/3) | 70 (2/3) | 23 (0/3) | 21 (0/2) | 0.216 |
| 16 | Kimi K3 | yes | camera | **55.5** | 74 (2/3) | 47 (1/3) | 69 (3/3) | 32 (0/3) | 47 (1/3) | 34 (0/2) | 0.832 |

Cells: mean AutoDrive Score (finished / runs). Score = 100 x route progress x penalties (pedestrian 0.5, vehicle 0.6,
static 0.65, red light 0.7, lane invasion 0.95). "Input: text" models get a structured scene description instead of
the camera (they have no vision on GMI). "Open weights: partial" = the open checkpoint differs from the API model
(Qwen3.8-Max: open weights are text-only; Qwen3.8-Flash: open "Flash-Next" vs production API).
Calibration, S2 only, 1 seed: GPT-6 Astra 100 (turn) / 23 (realtime); GPT-5.6 Sol, Grok 4.6, Gemini 4 Carbon 23 / 23.

### What we found
1. **The pedestrian test splits the field.** A pedestrian steps out from behind a parked van and stops in the lane.
   8 of 16 models hit it in all 3 seeds; 5 stopped in 2 of 3. Several said "stop" and hit it anyway: too late.
2. **Obeying rules is not seeing hazards.** GPT-6 Sol (98) and GLM-5.3 Flash (99) are the best at the red light
   and hit the pedestrian 3 out of 3 times.
3. **Open weights lead.** 4 of the top 5 are open-weight models. DeepSeek V4 Flash Vision (exp) is #2 at
   $0.073 a run: a quarter of #1, a ninth of GPT-6 Sol.
4. **Price is not quality.** Kimi K3 is the most expensive per run ($0.832) and last.
5. **Smart vs fast.** When the world keeps moving while the model thinks (realtime clock), pedestrian scores
   collapse: GPT-6 Astra 100 -> 23, DeepSeek V4 Flash Vision 72 -> 22. Best under realtime: GLM-5.3 (2/3).
6. **Nobody can steer at one decision per second.** With manual steering (S1M) 0 of 32 runs finished.
7. **Perception is the bottleneck (careful).** Qwen3.8-Flash scores 97 (3/3) on the pedestrian with a text
   description of the scene and 23 (0/3) with the camera. The text track gets exact distances, so this says the
   camera is the weak link, not that text is "better".

### Limits (read before quoting)
- 3 seeds per cell (calibration models 1): differences of a few points are noise.
- Lane-keeping assist on S1/S2/S3/S5: the model chooses manoeuvres, speed and when to stop, not the steering angle.
  An LLM makes about one decision per second; manual steering (S1M) is reported separately. See docs/method.md.
- A simulator, not a real car. Costs are GMI list prices; the full conversation is resent every turn.
- Red lights: runs before 2026-12-04 were re-checked with `scripts/audit_red_lights.py` (7 of 86 penalties removed
  as cars that had stopped before the line). New runs count crossing the stop line on red.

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
python scripts/find_clips.py                       # the moments worth showing, with the model's own words
python scripts/replay_render.py --clip ped:0 --presets chase,crosswalk,hood --captions   # cinematic replay, no API cost
```

## Credits
Tool interface after [DrivingBench](https://github.com/aditya-ramabadran/drivingbench_harness_v1) (MIT).
Simulator: [CARLA](https://carla.org). Models served by [GMI Cloud](https://gmicloud.ai). See NOTICE.
License: Apache-2.0.
