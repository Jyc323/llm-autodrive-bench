# Setup

You need a GMI Cloud API key for the models and, for real runs, CARLA 0.9.16 with a GPU. Everything except the CARLA
runs also works without CARLA (`--sim fake`).

## 1. Python side (any machine)
```bash
git clone https://github.com/Jyc323/llm-autodrive-bench && cd llm-autodrive-bench
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                     # add GMI_API_KEY
python -m pytest -q tests                # offline: fake simulator + a stub of the carla module
python -m autodrive probe                # which models support tools / vision, latency, $/run (~$0.05)
python -m autodrive run --sim fake --model Qwen/Qwen3.8-Flash --scenario S2   # rehearsal without CARLA
```
`probe` writes `results/probe_<date>.json`. Models that fail it are skipped; edit `configs/models.yaml` to change the
model list (IDs, prices, `track: vision|text`, `role: main|calibration|candidate`).

## 2. CARLA 0.9.16 server
CARLA 0.9.16 (Unreal Engine 4) is about 20 GB and needs a recent NVIDIA GPU. We used an RTX 5090 on Windows.

**Windows.** Download `https://downloads.carlasim.com/Windows/CARLA_0.9.16.zip` and extract it, for example to
`D:\CARLA\CARLA_0.9.16` (`tar -xf CARLA_0.9.16.zip` is more reliable than Expand-Archive for this archive). Start it:
```powershell
powershell -ExecutionPolicy Bypass -File scripts\start_carla.ps1 -CarlaRoot D:\CARLA\CARLA_0.9.16 -Window
```
Run the root `CarlaUE4.exe` from its own folder; a "Failed to open descriptor file" error means it was started from the
wrong place or an old instance is still running. Allow it through the firewall. It listens on port 2000.

**Linux.** Use the Linux package of 0.9.16 and run `./CarlaUE4.sh -RenderOffScreen`.

## 3. Python client for CARLA (Linux or WSL)
```bash
scripts/install_carla_client.sh          # .venv + requirements + carla==0.9.16 (Python 3.10-3.12)
python scripts/smoke_carla.py            # versions, map, a 5 s drive, results/smoke_front.jpg
```
**Server on Windows, client in WSL2:** turn on mirrored networking so `localhost:2000` reaches Windows. In
`%UserProfile%\.wslconfig`:
```
[wsl2]
networkingMode=mirrored
```
then `wsl --shutdown` and reopen WSL. To start or restart CARLA from WSL (also over SSH):
```bash
scripts/start_carla_from_wsl.sh direct   # or: task (needs scripts\register_carla_task.ps1 run once on the desktop)
```
`python -m autodrive batch <plan> --restart-carla` restarts a hung server between runs the same way.

## 4. Runs and results
```bash
python -m autodrive run --model Qwen/Qwen3.8-Flash --scenario S2 --clock turn
python -m autodrive batch configs/plan_pilot.yaml --dry-run   # cost estimate, then without --dry-run
python -m autodrive batch configs/plan_main.yaml              # the v1 plan (289 runs)
python -m autodrive leaderboard                               # results/leaderboard.md, summary.csv
```
Each run writes `results/runs/<id>/`: `outcome.json`, `trace.jsonl` (every tool call with the model's reason),
`run.mp4` (the model's camera with a HUD) and a CARLA recorder log on the server. Useful tools:

| Script | What it does |
|---|---|
| `scripts/show_run.py [run_id]` | print a run's trace: decisions, route position, end reason |
| `scripts/find_clips.py` | find the moments worth watching (stops, hits, red lights, ...) with the model's words |
| `scripts/replay_render.py` | re-render any moment from the CARLA recording with cinematic cameras (no API cost) |
| `scripts/make_montage.py` | the 3x3 cross-scenario montage |
| `scripts/audit_red_lights.py` | re-check red-light penalties of runs made before 2026-12-04 |
| `scripts/package_results.py` | bundle every run's outcome + trace and the leaderboard files into a zip for a GitHub Release |
| `scripts/prune_failed.py [--move]` | list (or move to results/failed/) runs that failed for API or budget reasons, so a batch redoes them |

Budget: runs are logged to `results/cost_ledger.csv` and stop at a hard cap (`--budget` for `run`, `budget_usd:` in a plan file for `batch`).
