#!/usr/bin/env bash
# Render the remaining YouTube / X shots (replays only: no API calls, no cost).
# Restart CARLA first. Run from the repo root:  bash scripts/render_video_shots.sh
# A shot that fails is reported and skipped; the others still render. Output: results/renders/
set -u
PY=.venv/bin/python
R="$PY scripts/replay_render.py"
run() { ls results/runs | grep -m1 "$1" || echo "MISSING_$1"; }
shot() { echo; echo "=== $1"; shift; "$@" || echo "!!! failed: $*"; }

GEM_S3=$(run 'gemini-3.8-flash_S3_s1_turn')
SOL_S3=$(run 'gpt-6-sol_S3_s1_turn')
GEM_S5=$(run 'gemini-3.8-flash_S5_s0_turn')
GEM_S2=20261202-194507_gemini-3.8-flash_S2_s2_turn_37a4
QWEN_HIT=20261202-110443_Qwen3.8-Flash_S2_s0_turn_597e

shot "H-slow: Qwen3.8-Flash hits the pedestrian, slow-mo"   $R --clip pedhit:0 --presets crosswalk,low_chase --captions --slowmo 2
shot "SAW: GLM-5.3 Flash says stop, still hits"            $R --clip pedhit:1 --presets hood,chase --captions
shot "RED: Gemini 3.8 Flash runs the seed-1 red light"     $R --run "$GEM_S3" --start 4 --end 13 --presets chase,drone --captions
shot "RED-ok: GPT-6 Sol stops at the same light"           $R --run "$SOL_S3" --start 4 --end 16 --presets chase,drone --captions
shot "RT: realtime clock, DeepSeek V4 Flash Vision hits (it stops with a pause)" $PY - <<'PY'
import json, re, sys
from pathlib import Path
sys.path.insert(0, "scripts")
import replay_render as rr
for run in sorted(Path("results/runs").glob("*deepseek-v4-flash-vision-exp_S2_s*_realtime*")):
    o = json.loads((run / "outcome.json").read_text())
    if o.get("collisions"):
        t = o["collisions"][0]["t"]
        rr.render(run, max(0, t - 6), t + 1, ["chase", "hood"], 1080, 1.0, True, "localhost", 2000)
        break
else:
    print("no realtime DeepSeek V4 Flash Vision hit found")
PY
shot "MAN: manual steering crash"                          $R --clip manual:0 --presets chase,side --captions
shot "RAIN: night rain beauty shot"                        $R --run "$GEM_S5" --start 3 --end 13 --presets orbit,low_chase
# split screen: both 10 s windows start ~3.5 s before the pedestrian appears
shot "SPLIT left: Gemini stops"                            $R --run "$GEM_S2" --start 4 --end 14 --presets chase --captions
shot "SPLIT right: Qwen hits"                              $R --run "$QWEN_HIT" --start 2 --end 12 --presets chase --captions
shot "SPLIT: side by side" ffmpeg -loglevel error -y \
  -i "results/renders/${GEM_S2}_chase_4-14s.mp4" -i "results/renders/${QWEN_HIT}_chase_2-12s.mp4" \
  -filter_complex "[0:v]scale=960:540[a];[1:v]scale=960:540[b];[a][b]hstack=shortest=1" \
  -c:v libx264 -crf 18 -pix_fmt yuv420p results/renders/split_stop_vs_hit.mp4
shot "MONTAGE: 3x3 across scenarios, 6 s, all verdicts at once"  $PY scripts/make_montage.py
echo; echo "Done. Files:"; ls -1t results/renders | head -30
