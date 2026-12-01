# Phase 0 checklist

Goal: CARLA 0.9.16 runs on the 5090 and is reachable from WSL; models are probed; pilot cost is known.
Tick each box and write down what happened (versions, errors, timings) at the bottom.

## A. On the Mac (no CARLA needed)
- [ ] `pip install -r requirements.txt` (Python 3.10+)
- [ ] `python -m pytest -q tests` (offline: fake simulator + stub carla)
- [ ] `python -m autodrive probe` -> `results/probe_<date>.json`. Expect about $0.05 for all models.
      Update `configs/models.yaml`: set `track:` from the probe (vision / text), drop `fail` models.
- [ ] Rehearsal: `python -m autodrive run --sim fake --model <a cheap model> --scenario S2` (a few cents).
      Watch `results/runs/<id>/run.mp4`, read `trace.jsonl`.

## B. Windows server (CARLA 0.9.16, UE4, ~20 GB)
Decided 2026-12-01: 0.9.16 instead of 1.0 (UE5 needs ~130 GB). Same Python API; 1.0 can be added later for hero shots
(recorder logs do NOT carry across versions, so hero scenes would be re-run there).
- [x] Downloaded and extracted: `D:\CARLA\CARLA_0.9.16\CarlaUE4.exe` (official URL https://downloads.carlasim.com/Windows/CARLA_0.9.16.zip;
      extract with `tar -xf`, not Expand-Archive).
- [ ] First start from the desktop (Remote Desktop): `powershell -ExecutionPolicy Bypass -File scripts\start_carla.ps1 -Window`.
      Allow it through the firewall. A town view should appear.

## C. WSL
- [ ] `%UserProfile%\.wslconfig`:
  ```
  [wsl2]
  networkingMode=mirrored
  ```
  then `wsl --shutdown` from PowerShell and reopen WSL.
- [ ] `git clone` the repo, `cp .env.example .env`, add the key.
- [ ] `scripts/install_carla_client.sh` (creates `.venv`, `pip install carla==0.9.16`; needs Python 3.10-3.12 in WSL:
      check `python3 --version`; otherwise `PY=python3.12 scripts/install_carla_client.sh`).
- [ ] Start CARLA from SSH: `scripts/start_carla_from_wsl.sh direct`. If CARLA starts but renders black frames
      or exits, use the Scheduled Task instead: run `scripts\register_carla_task.ps1` once on the desktop,
      stay logged in, then `scripts/start_carla_from_wsl.sh task`.
- [ ] `python scripts/smoke_carla.py` -> versions, map list, 5 s drive, `results/smoke_front.jpg`, `results/smoke_chase.png`.
      Check: the camera looks forward, the car moved, `scene` offsets look sane (left-positive).

## D. Pilot (<= $5)
- [ ] `python -m autodrive batch configs/plan_pilot.yaml --dry-run`, then without `--dry-run`.
- [ ] Look at every `run.mp4`; check `results/cost_ledger.csv`; write real $/run per model below.
- [ ] Fit `configs/plan_main.yaml` to the remaining budget.

## Open questions to settle here
- Which maps ship in the default 0.9.16 package (Town10HD_Opt is assumed; scenarios fall back to Town10HD).
- Vehicle blueprints present in 0.9.16 (ego tries tesla.model3, lincoln.mkz, audi.a2; van tries sprinter, t2, carlacola).
- `world.get_traffic_lights_from_waypoint` (S3 needs it).
- Steering feel: `MAX_STEER` (0.7) in `carla_sim.py` sets what 100% means.
- Where the recorder writes its `.log` on Windows (CARLA's Saved folder) and replay for hero shots.

## Notes
(write findings here)
