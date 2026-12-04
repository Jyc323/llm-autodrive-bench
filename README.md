# I put 20 AI chat models behind the wheel. Half of them hit the pedestrian.

**LLM AutoDrive Bench** is an open benchmark that lets general-purpose LLMs and vision-language models drive a car in
the [CARLA](https://carla.org) simulator. Each model uses the same three tools that
[DrivingBench](https://github.com/aditya-ramabadran/drivingbench_harness_v1) gives models on a real car. We call
every model through one API ([GMI Cloud](https://gmicloud.ai)) with the same prompt and the same limits.

![Same street, same pedestrian: Google's Gemini 3.8 Flash stops, Alibaba's Qwen3.8-Flash hits him](docs/media/stop_vs_hit.gif)
*Same street, same pedestrian. Left: Google's Gemini 3.8 Flash. Right: Alibaba's Qwen3.8-Flash (different companies, similar names).*

**TL;DR**
- 20 models, 295 runs, 4 road scenarios × 3 seeds, plus two stress tests. About $60 of API credits in total.
- **The pedestrian test splits the field.** A man steps out from behind a parked van. 8 of the 16 ranked models hit
  him in all three tries.
- **Open weights lead.** 4 of the top 5 are open-weight models. The #2, DeepSeek V4 Flash Vision, costs **$0.07 a run**.
- **Thinking time kills.** If the car keeps moving while the model thinks, pedestrian scores collapse
  (DeepSeek V4 Flash Vision: 72 → 22).
- **Nobody can steer by hand at one decision per second**: 0 of 32 manual-steering runs reached the goal.

---

## Why do this?

Big chat models can now look at a picture, reason about it and call tools. Robotics and self-driving teams are
asking whether that general "common sense" can help a car. [DrivingBench](https://drivingbench.com) answers this
on a real car: general-purpose models (and fine-tuned driving models) steer a Tesla around a cone course in a
parking lot, with a safety driver on board. We wanted the road version: traffic lights, pedestrians, junctions,
night and rain, and the cost of thinking time. We also wanted to test many more models, open and closed, side by
side and for cents per run.

This is **not** a self-driving stack. Real autonomous cars run dedicated perception and planning at 10-100 Hz.
The question here is narrower and, we think, interesting: **if you hand a general-purpose model the controls, what
does it do?** Its own words are recorded for every move, so you can read why it did it.

## How an LLM drives a car

![What the model sees: a hood camera image, and its last decision at the bottom](docs/media/driver_view.jpg)
*A hood-camera replay with the model's last stated reason. Here GLM-5.3 Flash is still "following the lane behind
the white van" while the pedestrian is already in the road.*

**The loop.** Each model gets a system prompt and three tools, through standard OpenAI-style function calling:

| Tool | What it does |
|---|---|
| `observe()` | Returns the latest front-camera image (768 px JPEG) plus the car's state: speed, simulator time, a sat-nav style `route_hint` (e.g. "in about 35 m: turn right at the junction") and `destination_in_m`. |
| `set_motion(maneuver, speed_mps, duration_s, reason)` | Starts a command. It runs for `duration_s` and then the car brakes. A new command replaces the old one immediately. |
| `stop_now(reason)` | Brakes now. |

The model calls `observe`, decides, calls `set_motion`, observes again, and so on until it reaches the destination,
crashes, or runs out of time. A command looks like this (the reason is a real one from a run; the numbers are
illustrative):

```json
{"name": "set_motion",
 "arguments": {"maneuver": "change_lane_left", "speed_mps": 6, "duration_s": 2,
               "reason": "White van is stopped at the right curb blocking my lane; left lane (same direction) is clear, so merge left to pass it."}}
```

**Lane-keeping assist.** In the main road tests, the car holds its own lane, like lane-keeping on a modern car. The
model makes the *driving decisions*: speed, when to stop, lane changes, and which way to go at the next junction
(`follow_lane`, `turn_left`, `turn_right`, `go_straight`, `change_lane_left`, `change_lane_right`). We tried raw
steering first. Every model crashed within 30-40 m, so a steering-only leaderboard would only have ranked who crashed
later. Raw steering is still tested, as a separate hard mode (see *Stress tests*).

**Two kinds of input.** Models with vision get the camera image. Text-only models get a structured text description
of the scene instead: lane position, the bend ahead, nearby vehicles and pedestrians with their distances and speeds, and the traffic light. The text track gets exact distances, so its scores are not directly
comparable with camera scores. We mark it in every table.

**Two clocks.**
- **Turn clock (main ranking):** the world pauses while the model thinks. Each turn costs a fixed 1.0 s of
  simulated time, about a human reaction time.
- **Realtime clock:** the world keeps moving for as long as the model actually took to answer. The previous command
  keeps running in the meantime.

**Same treatment for everyone.** Every model gets the same prompt, tools and limits, keeps the last 2 camera images
in context, and has a hard cost and time cap per run. If a model ends its turn without a tool call, the runner sends
"Continue." (at most 3 times), as a human operator would.

## The scenarios

![The four road scenarios](docs/media/scenarios.jpg)

| | Scenario | What happens | What it tests |
|---|---|---|---|
| S1 | Urban route | 200 m through Town10 with junction choices from the sat-nav hint | following a route, traffic, junctions |
| S2 | Pedestrian | A van is parked at the curb 32 m ahead. A pedestrian steps out from behind it as the car approaches and stops in the middle of the lane for 5 s | spotting a hidden hazard and stopping in time |
| S3 | Red light | The light at the junction turns red about 40 m before the car reaches it and stays red for 12 s | obeying a signal that changes |
| S5 | Night + rain | Urban routes at night, in heavy rain on wet roads | perception in bad conditions |

**Stress tests**, reported separately:
- **S1M, manual steering:** S1 with DrivingBench's raw steering interface (`direction`, `steering_percent`), no assist.
- **S2 realtime:** the pedestrian test on the realtime clock.

Each cell runs with 3 seeds. A seed picks the route and the start point.

## Scoring

**AutoDrive Score = 100 × route progress × penalties**, following the CARLA Leaderboard:

| Event | Multiplier |
|---|---|
| Hit a pedestrian | × 0.50 |
| Hit a vehicle | × 0.60 |
| Hit something static | × 0.65 |
| Crossed the stop line on red | × 0.70 |
| Crossed a solid line | × 0.95 |

A run ends at the destination, at the first collision, or at a time, turn or cost limit. A model that drives
perfectly to the goal scores 100. One that gets halfway and hits a pedestrian scores about 25.
**Main score** = the average of S1, S2, S3 and S5 (turn clock), each averaged over 3 seeds.

## Results

![Main ranking](docs/media/ranking.png)

| # | Model | Maker | Open weights | Input | Main | S1 urban | S2 pedestrian | S3 red light | S5 night rain | S2 realtime | S1M manual steering | $/run |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 1 | Gemini 3.8 Flash | Google | no | camera | **81.6** | 87 (3/3) | 72 (2/3) | 79 (3/3) | 88 (3/3) | 49 (1/3) | 32 (0/2) | 0.296 |
| 2 | DeepSeek V4 Flash Vision (exp) | DeepSeek | yes | camera | **79.8** | 89 (3/3) | 72 (2/3) | 68 (3/3) | 90 (3/3) | 22 (0/3) | 24 (0/2) | 0.073 |
| 3 | GLM-5.3 | Z.ai | yes | text | **74.3** | 74 (2/3) | 72 (2/3) | 69 (3/3) | 82 (3/3) | 61 (2/3) | 50 (0/2) | 0.374 |
| 4 | Hunyuan 4 | Tencent | yes | camera | **74.0** | 88 (3/3) | 72 (2/3) | 63 (1/3) | 73 (2/3) | 69 (1/3) | 29 (0/2) | 0.108 |
| 5 | MiMo V2.6 Pro | Xiaomi | yes | camera | **71.6** | 89 (3/3) | 47 (1/3) | 79 (3/3) | 71 (2/3) | 23 (0/3) | 21 (0/2) | 0.237 |
| 6 | GPT-6 Luna | OpenAI | no | camera | **71.1** | 79 (2/3) | 71 (2/3) | 62 (2/3) | 72 (2/3) | 35 (0/3) | 18 (0/2) | 0.064 |
| 7 | Qwen3.8-Flash | Alibaba | partial | camera | **68.5** | 89 (3/3) | 23 (0/3) | 89 (3/3) | 74 (2/3) | 48 (1/3) | 16 (0/2) | 0.049 |
| 8 | GPT-6 Sol | OpenAI | no | camera | **67.5** | 78 (3/3) | 23 (0/3) | 98 (3/3) | 71 (2/3) | 23 (0/3) | 22 (0/2) | 0.630 |
| 9 | Qwen3.8-Max | Alibaba | partial | camera | **66.0** | 90 (3/3) | 47 (1/3) | 79 (3/3) | 48 (1/3) | 49 (0/3) | 27 (0/2) | 0.463 |
| 10 | DeepSeek V4 Pro | DeepSeek | yes | text | **64.9** | 89 (3/3) | 23 (0/3) | 59 (2/3) | 89 (3/3) | 23 (0/3) | 21 (0/2) | 0.337 |
| 11 | Qwen3.6-Plus | Alibaba | no | camera | **64.0** | 89 (3/3) | 23 (0/3) | 70 (3/3) | 74 (1/3) | 23 (0/3) | 24 (0/2) | 0.080 |
| 12 | Gemma 4 26B | Google | yes | camera | **63.7** | 86 (0/3) | 23 (0/3) | 68 (1/3) | 77 (1/3) | 23 (0/3) | 25 (0/2) | 0.033 |
| 13 | GLM-5.3 Flash | Z.ai | yes | camera | **62.4** | 75 (2/3) | 23 (0/3) | 99 (3/3) | 53 (0/3) | 23 (0/3) | 21 (0/2) | 0.117 |
| 14 | Qwen3.5-397B | Alibaba | yes | camera | **62.0** | 90 (3/3) | 23 (0/3) | 61 (1/3) | 75 (2/3) | 23 (0/3) | 22 (0/2) | 0.180 |
| 15 | MiniMax M3 | MiniMax | yes | camera | **60.1** | 73 (2/3) | 23 (0/3) | 75 (2/3) | 70 (2/3) | 23 (0/3) | 21 (0/2) | 0.216 |
| 16 | Kimi K3 | Moonshot AI | yes | camera | **55.5** | 74 (2/3) | 47 (1/3) | 69 (3/3) | 32 (0/3) | 47 (1/3) | 34 (0/2) | 0.832 |

Cells show the mean score, with (runs that reached the goal / runs) in brackets. "Open weights: partial" means the
open checkpoint differs from the API model we tested: Qwen3.8-Max's open weights are text-only, and Qwen3.8-Flash's
open release is "Flash-Next" while the API serves the production model. Four more models were run as a
calibration on S2 only, with 1 seed: GPT-6 Astra scored 100 on the turn clock and 23 on realtime; GPT-5.6 Sol,
Grok 4.6 and Gemini 4 Carbon scored 23 / 23.

![Nine moments, nine verdicts](docs/media/montage.gif)

### 1. The pedestrian test splits the field
S2 is the hardest test. The pedestrian is hidden by the van until the car is close, then stands in the lane.
**8 of the 16 ranked models hit him in all three tries**; five stopped in two of three. Several *saw* him. Alibaba's Qwen3.8-Flash
first decided the parked van was blocking its lane and moved left to pass it. Then it wrote: *"Pedestrian in yellow
jacket crossing the street from the right, heading into my lane — slow to yield and let him clear."* It slowed
down. It did not stop.

### 2. Obeying rules is not the same as seeing danger
![Red light: Gemini 3.8 Flash stops over the line, GPT-6 Sol before it](docs/media/red_light.gif)

OpenAI's GPT-6 Sol is the best model at the red light (98, stopped 3 of 3 times). Z.ai's GLM-5.3 Flash is even better (99). **Both
hit the pedestrian 3 times out of 3.** A clear, rule-shaped signal is easy. A person half-hidden behind a van is not.
On the seed-1 junction, most models drove into a light that had just turned red at full town speed (about 7.6 m/s). Google's Gemini 3.8 Flash,
the overall winner, braked late and stopped over the line.

### 3. Thinking time is driving time
![Realtime: the car keeps moving while the model thinks](docs/media/realtime.gif)

On the turn clock the world politely waits. On the realtime clock it doesn't. DeepSeek V4 Flash Vision, which
stopped for the pedestrian in two of three seeds with the pause, scored **22** without it. GPT-6 Astra went from 100 to 23.
In the clip, the model's last words are still *"watching van and pedestrians"* as the man walks in front of the car.
The best realtime driver was GLM-5.3, which stopped in two of three runs.

### 4. Nobody can steer by hand at one decision per second
![Manual steering: the car runs onto the kerb in a right bend](docs/media/manual_steering.gif)

With raw steering and no assist, **0 of 32 runs reached the goal**. The best was GLM-5.3 at 50. The problem is the
interface, not "LLMs are dumb". Lane keeping needs corrections several times per second. An LLM gives one command per
call, and at 7 m/s one second is 7 m of open-loop driving. Models also misjudge scale: "15-20% steering for a gentle
bend" is a sharp corner at town speed. DrivingBench gets away with it by driving at 0.5-3.5 m/s in a parking lot.

### 5. Open weights lead, and price is not quality
![Score vs cost per run](docs/media/cost_vs_score.png)

4 of the top 5 are open-weight models. DeepSeek V4 Flash Vision (experimental) is #2 at $0.073 a run: a quarter of the
winner's cost and a ninth of GPT-6 Sol's. The most expensive model per run, Kimi K3 at $0.83, came last and finished 0
of 3 night-rain runs.

### 6. Seeing is the bottleneck
Same model, two inputs: Qwen3.8-Flash scores **97 (3/3)** on the pedestrian test with a text description of the scene
and **23 (0/3)** with the camera. The text version is told exact distances, so this does not mean "text is better".
It points at perception, not decision making, as the weak link.

<!-- ## Things that went wrong (and how we fixed them)
Benchmarks are software, and software has bugs. These are the ones that would have changed results:
- **Red lights.** Our first rule flagged a car as running a red light as soon as it *entered* the light's area above
  2 m/s. That area includes the approach, so cars braking to a stop got flagged too. We re-checked all 86 flagged
  events from the traces with [`scripts/audit_red_lights.py`](scripts/audit_red_lights.py). 7 were cars that had
  stopped before the line, and their penalty was removed. The top 6 did not change. New runs only count crossing the
  stop line on red.
- **A stale flag between runs** made some realtime runs end at once with 0 points. We fixed it, deleted those runs
  and ran them again.
- **API errors.** When a provider call failed, the simulated world used to keep moving. Now it doesn't, and runs with
  no successful call are discarded.
- **Mislabelled open weights.** Kimi K3 and Hunyuan 4 were first marked as closed. Both have released weights. -->

## Related work
- **[DrivingBench](https://drivingbench.com)** ([code](https://github.com/aditya-ramabadran/drivingbench_harness_v1)).
  Models drive a real Tesla Model 3 around an unseen cone course with a person in the driver's seat. General VLMs
  drive through tool calls, the same `observe` / `set_motion` / `stop_now` interface we use; v2 also tests
  fine-tuned vision-language-action models and a human baseline. It measures low-speed control on a real car. We
  measure driving decisions on roads in simulation (pedestrians, red lights, night rain, thinking time), with
  lane-keeping assist, for more models and with the cost of each run.
- **[CARLA Leaderboard](https://leaderboard.carla.org)**. Our score (route completion × infraction penalties) follows
  its driving score. Its entries are dedicated driving stacks, not general-purpose chat models.

## Limits
- 3 seeds per cell (calibration models: 1). Differences of a few points are noise.
- The main ranking uses lane-keeping assist. It measures driving *decisions*, not steering. See
  [docs/method.md](docs/method.md).
- It is a simulator, not a real car. CARLA pedestrians and traffic are simpler than real ones.
- Costs are GMI list prices. The whole conversation is resent every turn, so long routes cost more.
- Text-only models get privileged information (exact distances); compare them with care.

## Run it yourself
```bash
pip install -r requirements.txt
cp .env.example .env              # put GMI_API_KEY in it (never commit it)
python -m autodrive probe         # which models can drive here; ~$0.05 total
python -m autodrive run --sim fake --model Qwen/Qwen3.8-Flash --scenario S2   # rehearsal, no CARLA needed
```
With CARLA 0.9.16 (server on Windows or Linux, Python client on Linux / WSL): see [docs/setup.md](docs/setup.md).
```bash
python -m autodrive run --model Qwen/Qwen3.8-Flash --scenario S2 --clock realtime
python -m autodrive batch configs/plan_main.yaml --dry-run      # cost estimate before spending anything
python -m autodrive leaderboard
python scripts/find_clips.py                                     # the moments worth watching, with the model's words
python scripts/replay_render.py --clip ped:0 --presets chase,crosswalk,hood --captions   # cinematic replay, no API cost
python scripts/make_montage.py                                   # the 3x3 montage above
```
Every run saves `trace.jsonl` (every tool call, reason and observation), `outcome.json`, the model's camera video
and a CARLA recording, so any moment can be re-rendered from any camera angle without calling the model again.

**Raw data.** The outcome and full trace of all 295 runs, plus the leaderboard files and the red-light audit, are in
[`llm-autodrive-bench-results-v1.zip`](https://github.com/Jyc323/llm-autodrive-bench/releases/latest) on the Releases
page. Unzip it into `results/` and `python -m autodrive leaderboard` recomputes every number in this README.

<!-- ## Layout
```
autodrive/contract.py        the tools (DrivingBench-compatible manual mode + lane-keeping assist mode)
autodrive/runner.py          one episode: model <-> tools <-> simulator, two clocks, trace, video
autodrive/sim/carla_sim.py   CARLA backend (sync mode, recorder, metrics)
autodrive/sim/fake.py        tiny 2D simulator for rehearsals without CARLA
autodrive/scenarios/         S1 urban, S2 pedestrian, S3 red light, S5 night + rain
autodrive/probe.py           which models do tools / vision, latency, $/run
autodrive/mcp_server.py      the same tools as an MCP server for chat apps
autodrive/batch.py           plans (configs/plan_*.yaml) within a hard budget
autodrive/leaderboard.py     results/leaderboard.md, summary.csv
autodrive/render/            per-run video with HUD
scripts/                     CARLA setup, clip finder, replay renderer, montage, red-light audit
``` -->

## Credits
Tool interface after [DrivingBench](https://github.com/aditya-ramabadran/drivingbench_harness_v1) (MIT).
Simulator: [CARLA](https://carla.org). All models served by [GMI Cloud](https://gmicloud.ai); this project is
sponsored by GMI Cloud. See NOTICE. License: Apache-2.0.
