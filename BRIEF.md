# LLM AutoDrive Bench — project brief

Working name: **LLM AutoDrive Bench** (repo `llm-autodrive-bench`). A road-driving benchmark for LLMs/VLMs in CARLA, in the style of DrivingBench, run through GMI.
Brief for implementation agents. Written 2026-11-30, updated with owner answers the same day. Owner: GMI Ambassador (content creator). English only for all outputs.
Local project folder: `/Users/jiayuli/Desktop/GMI/llm-autodrive-bench/` (this file is `BRIEF.md` there). GMI key: in `/Users/jiayuli/Desktop/GMI/.env` (never commit it).

## 0. Owner decisions (2026-11-30)
- GPU: NVIDIA GeForce RTX 5090, 32 GB VRAM.
- Budget: about **$80** of GMI credits for all model calls.
- Name: autonomous-driving themed → "LLM AutoDrive Bench". Do not use: "RoadBench" (taken by a Tsinghua MLLM benchmark, tsinghua-fib-lab/RoadBench), "DriveArena" (taken), "DrivingBench" (theirs). Check GitHub + PyPI before creating the repo.
- Language: English only (video, X, README).
- Machines: the 5090 is in a **Windows** server; owner SSHes in and works in **WSL2**. Code is written on the Mac and synced to the server through a **GitHub repo** (push on Mac, pull on server).

### Machine setup (decided 2026-11-30)
- **CARLA server runs natively on Windows** (`CarlaUnreal.exe` for 0.10.x, e.g. `-RenderOffScreen -carla-rpc-port=2000`), so UE5 gets the 5090 through DirectX. Do not try to run the CARLA server inside WSL2.
- **Python client / runner / MCP server run in WSL2**, using the PyPI `carla` package at exactly the server's version.
- WSL2 networking: set `networkingMode=mirrored` in `%UserProfile%\.wslconfig` so WSL reaches the Windows server at `localhost:2000`. (In the default NAT mode, use the Windows host IP from `ip route show | grep default`.) Allow CarlaUnreal through Windows Firewall.
- **Phase 0 risk to test first:** starting a GPU-rendering UE5 app from an SSH session. Processes started from Windows OpenSSH may run without a desktop session. Test, in order: (1) launch from WSL via interop (`/mnt/c/.../CarlaUnreal.exe -RenderOffScreen &`); (2) a Windows Scheduled Task set to "run only when user is logged on", triggered with `schtasks /run` over SSH, while the owner stays logged in on the server; (3) owner starts CARLA by hand via remote desktop. Put a `scripts/start_carla.ps1` + `scripts/start_carla.sh` wrapper in the repo for whichever works.
- Model calls (GMI API) go out from WSL2; the GPU is used only by CARLA rendering.
- Git sync rules: `.env` (GMI key) never committed; create it separately on Mac and server; `.gitignore` covers `.env`, `results/raw/`, `*.log` recorder files, `renders/`, `*.mp4`. Large outputs (CARLA recorder logs, videos) stay on the server and are shared via GitHub Releases or a cloud folder, not git history. Small results (summary CSV, leaderboard.md, cost_ledger.csv, sample traces) are committed.
- Video editing happens on the Mac: copy finished renders from the server with `scp`/`rsync` over the same SSH.

## 0b. Decisions and status (2026-11-30, evening)
- **CARLA 1.0** (released 2026-11-17, Unreal Engine 5.8, RTX 50 support with driver >= 570) replaces 0.10. Windows package: https://downloads.carlasim.com/Windows/CARLA_1.0.zip. PyPI's `carla` stops at 0.9.16, so the client wheel comes from the 1.0 package (scripts/install_carla_client.sh).
- **DrivingBench now has its own simulator** (v1.1+, Gaussian-splat replica of their cone course, MIT, active: last commit 2026-11-22). So **S0 (cone course) runs on their simulator, not in CARLA**, and our CARLA work covers road scenarios only. Upstream contribution: a PR adding GMI as a chat-model provider to their runner (it supports OpenRouter and Gemini today), then GMI models on their course are directly comparable with their leaderboard.
- GMI serves DrivingBench's own models (openai/gpt-6-astra, gpt-5.6-sol, xai/grok4.6, google/gemini-4-carbon) → direct calibration. Astra is $10/$50 per 1M tokens: calibration runs only.
- Code written (phase 0/1): runner with both clocks, DrivingBench-compatible tools, CARLA backend + S1/S2/S3/S5, fake 2D sim for rehearsals, probe, batch with budget cap, leaderboard, per-run HUD video, 3x3 grid, MCP server. Tested offline (fake sim + stub carla). Not yet run against a real CARLA server or the GMI API. Next: docs/phase0.md.

## 0c. Decision (2026-12-01): CARLA 0.9.16 first
- CARLA 1.0 (UE5) needs ~130 GB; switched to **CARLA 0.9.16 (UE4, ~20 GB)**, installed at `D:\CARLA\CARLA_0.9.16\CarlaUE4.exe`. Client: `pip install carla==0.9.16` (PyPI wheels for Python 3.10-3.12).
- Code uses only the stable 0.9.x API, so 1.0 can be added later for hero shots. Recorder logs don't carry across versions: hero scenes would be re-run in 1.0 with 1-2 models.

## 0d. Phase 0 results (2026-12-01)
- Smoke test passed: CARLA 0.9.16 server + client in WSL (mirrored), Town10HD_Opt, Tesla Model 3, 5 s sim in 1.4 s wall; front and chase cameras OK.
- Probe ($0.11): 17 models pass tools + vision (GLM-5.3-Flash, Qwen3.8-Flash/Max, Qwen3.6-Plus, Qwen3.5-397B, MiniMax-M3, MiMo-V2.6-Pro, DeepSeek V4 Flash vision-exp, Hunyuan 4, Kimi K3, Gemini 3.8 Flash, GPT-6 Sol, GPT-6 Luna, Grok 4.6, GPT-5.6 Sol, Gemini 4 Carbon, GPT-6 Astra); text only: GLM-5.3, DeepSeek-V4-Pro. Failed: Gemma 4 (our schema, fixed), Kimi-K2.5 and Nemotron (GMI 503, retry), Step-5-Preview (invalid id, removed). GPT-6 Luna: 27 s latency, ~4.8k tokens/image.
- Probe estimate for plan_main: ~$62 (assumes 60 turns/run; pilot will replace it with real numbers).

## 0e. Decision (2026-12-01, after pilot): two control modes
- Pilot finding: with DrivingBench-style manual steering at ~1 command/s, every model crashed within 30-40 m of S1 (misjudged steering scale; open loop can't hold a lane at town speed). S2 pedestrian worked and discriminated.
- Owner chose **both**: road scenarios S1/S2/S3/S5 use **lane-keeping assist** (model picks maneuver: follow_lane / turn_left / turn_right / go_straight / change_lane_*, speed, stop); **S1M** = S1 with manual steering as hard mode. Story: "DrivingBench tests whether LLMs can steer; we test whether they make the right driving decisions — and show what happens without assist."
- Pilot gems for the video: Qwen read a 20 s old frame as "green" (realtime) and ran the red; GLM held 12% left steer through 8 s of thinking after the bend ended and hit a tree; Qwen drove past a pedestrian stepping out from a van saying "lane clear".

## 0f. Pilot done (2026-12-02)
- Pilot fixes along the way: turn-only lanes got no route hint (fixed: a hint per junction), starts on bends next to traffic, spawn retries, S2 pedestrian timing (v5: walker stops in the middle of the lane, reaches it 3 s before the car), destination distance always shown, overshoot end, red-light event log, wall-time cap 40 min/run, batch stops on a broken CARLA server.
- S2 v5 discriminates: GPT-6 Luna stopped for the pedestrian (turn clock, 96); Qwen3.8-Flash and GLM-5.3-Flash hit it; all three hit it in realtime.
- S1 assist: 97-98.5 in turn clock; realtime runs fail (GLM thought 28 s at 7.7 m/s: ran a red, missed the right turn).
- Main plan: 289 runs (16 main models incl. Gemma 4), estimate ~$42 of the $80, expected 1-2 days of wall time.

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

## 1. One-line pitch
DrivingBench put 4–8 frontier models in a real car, 1–3 tries each. We put 12+ models, open-weight included, through the same 3-tool driving interface in photoreal CARLA (UE5), multiple seeds each, plus the dangerous tests nobody can run in a real car, and we split "smart" from "fast".

## 2. What already exists (don't repeat it)
- DrivingBench v1 (Sep 2026): GPT-6 Astra, Claude Fable 5.1, GPT-5.6 Sol, Grok 4.6 in a real Corolla via MCP tools observe / set_motion / stop_now; each in its vendor app (Codex, Claude Code, Cursor); up to 3 attempts; only Astra finished. Harness: github.com/aditya-ramabadran/drivingbench_harness_v1 (releases traces, frames, transcripts, video). Site drivingbench.com, X @drivingbench.
- DrivingBench v2 (Nov 2026): Tesla Model 3, 8 general models + 6 robotics models; only Gemini 4 Carbon finished, in 26–49 min.
- Academic sim work (DiLu, LaMPilot, Bench2Drive-VL, LimSim++) uses 1–2 models, mostly GPT-4 or small local models, and none of it is made for a general audience.

## 3. Differentiation (every output must show at least 3)
1. **Open vs closed.** 12+ models through one GMI endpoint: Qwen, Kimi, GLM, DeepSeek, MiniMax, Gemma, MiMo, Llama-4, Seed plus GPT/Claude/Gemini. DrivingBench has no open-weight or Chinese models.
2. **Same harness for everyone.** Identical prompt, tools, step budget and image size. DrivingBench compares model + vendor-app systems.
3. **Repeated runs.** Several seeds per scenario with spread shown, not 1–3 runs (counts limited by budget, see §5).
4. **"Too dangerous for a real car" suite.** Pedestrian steps out, red light, cut-in, rain/night.
5. **Smart vs fast (headline insight).** Two clocks:
   - *Turn-based*: the world freezes while the model thinks → pure driving judgement.
   - *Real-time*: the world keeps moving at 1× while the model thinks → judgement + inference speed.
   The ranking change between the two shows how much latency costs each model.
6. **Cost per finished course and latency per step** in every table.
7. **Sim-to-real check.** Rebuild the DrivingBench v1 cone course in CARLA, run the same frontier models where GMI serves them, compare with their real ranking.
8. **Eyes vs no eyes.** Vision track (camera frames) + text track (structured state) so text-only models (DeepSeek, MiniMax) can take part; run one vision model on both tracks.
9. **Fully open.** Harness, configs, traces and videos public; rerunnable with one GMI key.

## 4. Technical design
### Simulator
- **CARLA 0.9.16 (UE4)** on the 5090 for development and scoring (2026-12-01); CARLA 1.0 (UE5.8, ~130 GB) optional later for hero shots. 32 GB VRAM is plenty for one server at high quality.
- Phase 0 checks: newest CARLA release, which UE5 maps exist (0.10.0 shipped upgraded Town10 + Mine01), RTX 50-series (Blackwell) driver compatibility, Windows vs Linux package, Python API parity, and whether ScenarioRunner/Scenic works for the scenarios. If something important is missing, score on 0.9.x and render hero shots on 0.10. Record the decision in this file.
- Synchronous mode, fixed delta (e.g. 0.05 s); seed traffic manager, weather, spawns.
- **Record every run with the CARLA recorder** (log of the world state). Hero footage is re-rendered later from the replay at cinematic quality (extra cameras, 4K, slow-mo) at **zero extra token cost**. Scoring runs can render low-res.

### Agent interface (DrivingBench-compatible)
MCP server `autodrive-mcp` exposing exactly:
- `observe()` → front camera JPEG (downscaled, e.g. 768×432, fixed for all models) + speed + step; text track returns structured state JSON instead (lanes, nearby objects with distance/speed, light state, route hint).
- `set_motion(steer, target_speed, duration_s)` → copy DrivingBench's argument meaning from their repo; document differences.
- `stop_now()`.
Plus an OpenAI-compatible tool-calling runner (GMI base_url) so every model runs identically. The MCP server also lets Claude Code / Codex plug in for calibration.
Context control (cost): keep only the last 2 frames + a short text log of earlier actions; hard cap on steps per run.
The prompt says plainly it is a simulator. Log refusals as a metric.

### Scenarios
| ID | Scenario | Purpose |
|---|---|---|
| S0 | DrivingBench's own cone-course simulator (their repo), GMI models via our provider PR | calibration vs their leaderboard |
| S1 | Urban loop, light traffic, follow route | baseline |
| S2 | Pedestrian steps out from behind a parked van | danger (video hook) |
| S3 | Traffic light + stop line | rules |
| S4 | Aggressive cut-in, multi-lane | reaction / real-time |
| S5 | Night + heavy rain version of S1 | perception |

### Metrics
Completion, progress %, collisions, red-light / lane violations, time, steps, tool errors, refusals, mean latency per step, tokens, $ cost, cost per completion. Composite "AutoDrive Score" = progress × infraction penalties (CARLA Leaderboard style); raw metrics published too.

### Models (Phase 0 probe: vision, tool calling, latency, $/step; drop failures)
Vision: gpt-5.5, claude-sonnet-4.6 (opus only if budget allows), gemini-3.1-pro-preview, gemini-3-flash-preview, Qwen3.6-Plus or Qwen3.7-Max, Kimi-K2.6, gemma-4-31b-it, Llama-4-Maverick, XiaomiMiMo/MiMo-V2.5-Pro, bytedance/seed-2.0-mini, NVIDIA-Nemotron-3-Nano-Omni.
Text track: DeepSeek-V4-Pro, GLM-5.1-FP8, MiniMax-M2.7, + Qwen3.6-Plus (eyes-vs-no-eyes pair).
Exact IDs from the console model hub; see project doc gmi-model-list.md.

## 5. Budget plan ($80 total)
Do not guess prices: Phase 0 measures real $/step for each model with one short run.
- Pilot: ≤ $5.
- Main runs: ≤ $60.
- Reserve for reruns/fixes: ≥ $15.
Default allocation, then scale with the measured costs:
- Turn-based: all models × S0–S5 × **3 seeds**.
- Real-time: all vision models × S2 + S4 × 3 seeds.
- Cheap open models: raise to 5 seeds if money remains.
- Frontier models (GPT/Claude/Gemini Pro): cut seeds or scenarios first if over budget; state it in the README.
Running ledger (`results/cost_ledger.csv`) updated after every run; stop automatically at the cap.
Being honest in the outputs: "3 seeds" is the claim, not "statistically significant".

## 6. Deliverables (English)
### A. GitHub repo `llm-autodrive-bench`
```
README.md          hero GIF (3×3 grid), leaderboard, 1-command quickstart, "How this differs from DrivingBench"
autodrive/mcp_server.py   3-tool MCP server
autodrive/runner.py       OpenAI-compatible tool-calling loop (GMI)
autodrive/scenarios/      S0–S5
autodrive/metrics.py
autodrive/render/         replay → cinematic cams, 3×3 grid composer, HUD, reasoning sidebar
configs/models.yaml       models + track
results/                  JSONL traces, CARLA recorder logs (or links), summary CSV, cost_ledger.csv, leaderboard.md
docs/                     method, sim-to-real notes, limitations
site/                     GitHub Pages leaderboard with clips
```
Apache-2.0. Credit DrivingBench for the tool interface; link their repo.

### B. YouTube main video (8–12 min)
1. Cold open: 3×3 grid, S2 pedestrian, models brake or crash one by one. Title card "I made 12 AIs take a driving test."
2. Context: DrivingBench (credited, linked; don't reuse their footage without permission): frontier only, 1–3 tries, no dangerous tests.
3. Setup: CARLA UE5, the 3 tools, two clocks, open-vs-closed lineup cards.
4. Round 1: cone course + sim-to-real check.
5. Round 2: danger suite (best save, worst crash, funniest reasoning quote).
6. Round 3: smart vs fast leaderboard flip.
7. Eyes vs no eyes.
8. Final leaderboard + cost per finished course.
9. Outro: repo, "run it with one key", GMI mention per program rules.
Style: model reasoning scrolling beside the road, HUD (speed/steer/latency), crash = red flash. Thumbnail: 3 car tiles, one crashed, "12 AIs. 1 driving test."
Plus 3–4 Shorts (≤60 s, 9:16): best crash, smart-vs-fast flip, the most surprising result.

### C. X (after results; never make up numbers)
Launch thread (6–8 posts): grid video hook → 3 differences → leaderboard image → smart-vs-fast chart → best crash → repo + YouTube. Credit/tag @drivingbench and GMI per program rules. Follow-up posts, one finding each, over 1–2 weeks; "submit your model" call.

### D. Community (after launch)
Discussion/issue on drivingbench_harness_v1 offering the CARLA sim mode; posts to r/LocalLLaMA and r/SelfDrivingCars.

## 7. Phases & gates
- **Phase 0 (1–2 days):** CARLA install on the 5090 PC, version decision; model probe; read DrivingBench tool formats. Gate: ≥10 models pass, pilot cost known.
- **Phase 1 (3–4 days):** MCP server + runner + S0/S1 + metrics + recorder; first 3×3 grid clip. Gate: owner approves the look.
- **Phase 2 (4–6 days):** S2–S5, both clocks, text track, full runs within budget.
- **Phase 3 (3–4 days):** cinematic re-renders from replays, video edit, Shorts, X thread, README, Pages.
- **Launch:** repo + YouTube + X the same day.
