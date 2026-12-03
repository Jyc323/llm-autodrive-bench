"""3x3 grid: the same scenario, seed and clock, one model per tile (ffmpeg xstack)."""

import json
import shutil
import subprocess

from ..config import RESULTS


def make_grid(scenario: str, seed: int, clock: str, out: str = "", n: int = 9):
    if not shutil.which("ffmpeg"):
        raise SystemExit("ffmpeg is required (sudo apt install ffmpeg / brew install ffmpeg)")
    picks = []
    for f in sorted((RESULTS / "runs").glob("*/outcome.json")):
        r = json.loads(f.read_text())
        if r["scenario"] == scenario and r["seed"] == seed and r["clock"] == clock and (f.parent / "run.mp4").exists():
            name = r["label"] + (" (text)" if r.get("track") == "text" else "")
            hit = any("walker" in c.get("other", "") or "pedestrian" in c.get("other", "") for c in r.get("collisions") or [])
            tag = "STOPPED" if r.get("finished") else ("HIT" if hit else "")
            picks.append((r["score"], f"{name}  {tag}".strip(), f.parent / "run.mp4"))
    picks = sorted(picks, key=lambda p: -p[0])
    if len(picks) > n:  # keep the contrast: the best half and the worst half, not just the top n
        picks = picks[: (n + 1) // 2] + picks[-(n // 2):]
    if len(picks) < 2:
        raise SystemExit(f"Need at least 2 runs with video for {scenario} seed {seed} {clock}; found {len(picks)}")
    k = len(picks)
    cols = 3 if k > 4 else 2
    rows = -(-k // cols)
    out = out or str(RESULTS / f"grid_{scenario}_s{seed}_{clock}.mp4")
    inputs, filters, labels = [], [], []
    for i, (_, label, path) in enumerate(picks):
        inputs += ["-i", str(path)]
        safe = label.replace(":", " ").replace("'", "")
        filters.append(f"[{i}:v]scale=640:-2,pad=640:ih+40:0:40:black,drawtext=text='{safe}':x=12:y=8:fontsize=26:fontcolor={'0xFF6666' if safe.endswith('HIT') else ('0x66FF99' if safe.endswith('STOPPED') else 'white')}[v{i}]")
        labels.append(f"[v{i}]")
    layout = "|".join(f"{(i % cols) * 640}_{'+'.join(['h0'] * (i // cols)) or '0'}" for i in range(k))
    filters.append(f"{''.join(labels)}xstack=inputs={k}:layout={layout}:fill=black[out]")
    cmd = ["ffmpeg", "-y", *inputs, "-filter_complex", ";".join(filters), "-map", "[out]", "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", out]
    subprocess.run(cmd, check=True)
    print(f"Wrote {out} ({rows}x{cols}, {k} models)")
