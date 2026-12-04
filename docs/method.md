# Method (draft)

## Interface
The model gets a system prompt and three tools copied from DrivingBench v1.2 (`drivingbench_sandbox`):
`observe()`, `set_motion(direction, steering_percent, speed_mps, duration_s, reason)`, `stop_now(reason)`.
A command runs for its lifetime and then brakes; a new command replaces it at once.

Differences from DrivingBench, on purpose:
| | DrivingBench | Here |
|---|---|---|
| Place | parking lot cone course (real car + their splat simulator) | CARLA town roads (Town10HD, CARLA 0.9.16 / UE4) |
| Speed range | 0.5-3.5 m/s | 0.5-14 m/s on roads |
| Steering 100% | operator's wheel-angle setting | `MAX_STEER` (0.7 of CARLA's full lock) |
| observe | camera images + car state | same, plus `route_hint` (sat-nav style); text track: `scene` instead of images |
| Harness | each vendor's chat app | one plain tool-calling loop for every model (same prompt, tools, context policy) |
| Attempts | up to 3 per conversation | one attempt per seed, several seeds |

Context policy: the last 2 camera images are kept; older ones are replaced by a placeholder.
If a model ends its turn without a tool call, the runner sends "Continue." (at most 3 times), like an operator would.

## Control modes (decided 2026-12-01 after the pilot)
- **assist** (all road scenarios S1, S2, S3, S5): the car keeps its lane by itself (pure-pursuit lane following).
  The model decides: speed, stopping, lane changes and which way to go at the next junction:
  `set_motion(maneuver, speed_mps, duration_s, reason)` with maneuver in follow_lane, turn_left, turn_right,
  go_straight, change_lane_left, change_lane_right. Same observe / stop_now, same lifetime and expiry rules.
  This tests driving decisions (pedestrians, lights, routes), the part DrivingBench does not cover.
- **manual** (S1M, hard mode): DrivingBench's raw steering interface on the same S1 route.
Why: in the pilot every model crashed within 30-40 m of S1 with manual steering. At one command per second,
open-loop steering cannot hold a lane at town speed, and models misjudged scale (15-20% wheel for a "gentle
bend" is a tight turn at 7 m/s). The leaderboard would only have ranked who crashed later.

Provider workaround: some backends reject a history in which the same tool call repeats in consecutive rounds
(Qwen3.6-Plus on GMI: HTTP 400 "Repetitive tool calls detected", hit on S5 while observing at a red light). Only
after that error, for that run only, runs of identical rounds are collapsed to the last one plus a short note. The
trace records it as a "workaround" event; all other runs keep the full policy above.

## Clocks
- **turn**: the world waits while the model thinks; every model turn costs a fixed 1.0 s of simulator time (a human-like reaction time).
- **realtime**: every model turn costs its measured latency in simulator time while the last command keeps running.
Both are deterministic given the seed and the recorded latencies.

## Scoring
AutoDrive Score = 100 x route progress x penalties. Penalties follow the CARLA Leaderboard:
pedestrian collision 0.50, vehicle 0.60, static 0.65, red light 0.70; plus 0.95 per solid-line lane invasion (ours).
Red lights are counted when the car crosses the stop line on red (leaves the light's trigger area forward while it is red). Runs before 2026-12-04 used a looser rule (entering the area above 2 m/s), which also flagged cars braking to a stop; `scripts/audit_red_lights.py` re-checks those runs from their traces.
A run ends at the destination (stopped within 6 m), at the first collision, or at a time / turn / cost limit.

## Limitation: we do not test low-level steering on roads (recorded 2026-12-01)
Road scenarios S1/S2/S3/S5 use lane-keeping assist, so the leaderboard measures driving *decisions*, not whether an
LLM can hold a lane with the steering wheel. Only S1M (manual, hard mode) touches that, on one route.

Why manual steering fails on roads with today's LLMs (pilot evidence, 2026-12-01):
- **Control rate.** Lane keeping is a closed loop that needs corrections several times per second. An LLM gives one
  command per call. Measured latency per call in the pilot: Qwen3.8-Flash 2-8 s, GLM-5.3-Flash 1-16 s,
  GPT-6 Luna 7-85 s. Even with the world paused (turn clock), each command is held open-loop for >= 1 s.
- **Distance per decision.** At 7 m/s (town speed) one second is 7 m. A 3 degree heading error alone becomes ~0.4 m
  of lateral drift per decision, and a held steering command keeps turning the car the whole time.
  DrivingBench avoids this by driving at 0.5-3.5 m/s in a parking lot (1 s ~ 1-3 m).
- **Scale and geometry from one image.** Models chose 15-20% steering for a "gentle bend"; at 7 m/s that is a turn of
  roughly 20-30 m radius, i.e. a sharp corner. They also cannot read their own heading error precisely from a
  single frame.
- Result: every model crashed within 30-40 m on S1 with manual steering (6/6 runs), so a manual-only leaderboard
  would rank who crashed later, not who drives better.
So the limitation is the interface x speed x latency combination, not proof that LLMs "can't steer" in principle.

Possible follow-up (not in v1): a cheap S1M ablation that separates the causes:
(a) control rate: turn clock at 1.0 s vs 0.25 s per decision (world paused, so latency is removed);
(b) speed cap: 3 / 5 / 7 m/s. Output: "maximum speed at which each model can still hold a lane".
If models still fail at 0.25 s and 3 m/s, the bottleneck is spatial reasoning, not latency.

## Honesty rules for the write-up
- "N seeds" is the claim, not significance.
- Costs are GMI list prices from /v1/models (date stated); account discounts ignored.
- Road scenarios use lane-keeping assist: say so wherever results are shown (see Limitation above).
- The sim is not a real car. The cone-course comparison with DrivingBench uses their own simulator.
