# Method (draft)

## Interface
The model gets a system prompt and three tools copied from DrivingBench v1.2 (`drivingbench_sandbox`):
`observe()`, `set_motion(direction, steering_percent, speed_mps, duration_s, reason)`, `stop_now(reason)`.
A command runs for its lifetime and then brakes; a new command replaces it at once.

Differences from DrivingBench, on purpose:
| | DrivingBench | Here |
|---|---|---|
| Place | parking lot cone course (real car + their splat simulator) | CARLA town roads (UE5) |
| Speed range | 0.5-3.5 m/s | 0.5-14 m/s on roads |
| Steering 100% | operator's wheel-angle setting | `MAX_STEER` (0.7 of CARLA's full lock) |
| observe | camera images + car state | same, plus `route_hint` (sat-nav style); text track: `scene` instead of images |
| Harness | each vendor's chat app | one plain tool-calling loop for every model (same prompt, tools, context policy) |
| Attempts | up to 3 per conversation | one attempt per seed, several seeds |

Context policy: the last 2 camera images are kept; older ones are replaced by a placeholder.
If a model ends its turn without a tool call, the runner sends "Continue." (at most 3 times), like an operator would.

## Clocks
- **turn**: the world waits while the model thinks; every model turn costs a fixed 1.0 s of simulator time (a human-like reaction time).
- **realtime**: every model turn costs its measured latency in simulator time while the last command keeps running.
Both are deterministic given the seed and the recorded latencies.

## Scoring
AutoDrive Score = 100 x route progress x penalties. Penalties follow the CARLA Leaderboard:
pedestrian collision 0.50, vehicle 0.60, static 0.65, red light 0.70; plus 0.95 per solid-line lane invasion (ours).
Red lights are counted when the car is inside a red light's area at more than 2 m/s (simplified).
A run ends at the destination (stopped within 6 m), at the first collision, or at a time / turn / cost limit.

## Honesty rules for the write-up
- "N seeds" is the claim, not significance.
- Costs are GMI list prices from /v1/models (date stated); account discounts ignored.
- The sim is not a real car. The cone-course comparison with DrivingBench uses their own simulator.
