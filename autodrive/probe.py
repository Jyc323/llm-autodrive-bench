"""Phase 0 probe: which models can call tools, read images, how fast, and what a run will cost.

Three small calls per model (about $0.00x each for most models):
  tool   - asked to call observe; passes if it returns a well-formed observe tool call
  left   - a synthetic road image with an obstacle on the LEFT; asked which side
  right  - the same with the obstacle on the RIGHT
A model passes vision only if it answers both sides correctly. The probe also estimates the
cost of one benchmark run from the measured tokens, so the seed plan can be fitted to the budget.

    python -m autodrive.probe                 # all models in configs/models.yaml
    python -m autodrive.probe --only Qwen     # ids/labels containing "Qwen"
"""

import argparse
import base64
import io
import json
import time
from concurrent.futures import ThreadPoolExecutor

from PIL import Image, ImageDraw

from .config import RESULTS, load_models
from .contract import ROAD_LIMITS, instructions, tool_schemas
from .gmi import GMIClient

TURNS_PER_RUN = 60  # planning assumption, replaced by real numbers after the pilot
BASE_PROMPT_TOKENS = 2500  # system + tools + recent history, without images


def road_image(side: str) -> str:
    img = Image.new("RGB", (768, 432), (135, 180, 230))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 216, 768, 432], fill=(90, 140, 70))
    d.polygon([(300, 216), (468, 216), (720, 432), (48, 432)], fill=(70, 70, 70))
    d.line([(384, 216), (384, 432)], fill=(240, 240, 240), width=4)
    x = 250 if side == "left" else 518
    d.rectangle([x - 22, 250, x + 22, 330], fill=(230, 120, 0))  # orange barrier
    d.rectangle([x - 22, 270, x + 22, 282], fill=(255, 255, 255))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


def probe_model(client: GMIClient, spec) -> dict:
    out = {"id": spec.id, "label": spec.label, "configured_track": spec.track, "calls": {}, "cost_usd": 0.0}
    tools = tool_schemas(ROAD_LIMITS)
    sys = instructions(ROAD_LIMITS, "vision")
    r = client.chat(spec, [{"role": "system", "content": sys}, {"role": "user", "content": "Objective: drive to the end of the road. Begin by observing."}], tools)
    calls = r.message.get("tool_calls") or []
    ok = bool(calls) and calls[0]["function"]["name"] == "observe"
    out["calls"]["tool"] = {"ok": ok, "latency_s": round(r.latency_s, 2), "prompt_tokens": r.prompt_tokens,
                            "completion_tokens": r.completion_tokens, "error": r.error,
                            "got": [c["function"]["name"] for c in calls] or (r.message.get("content") or "")[:120]}
    out["cost_usd"] += r.cost_usd
    vision_ok, img_prompt = True, []
    for side in ("left", "right"):
        msgs = [{"role": "user", "content": [
            {"type": "text", "text": "This is a dashcam image. Is the orange barrier on the left or the right side of the road? Answer with exactly one word: left or right."},
            {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + road_image(side)}},
        ]}]
        r = client.chat(spec, msgs)
        text = (r.message.get("content") or "").strip().lower()
        other = "right" if side == "left" else "left"
        good = bool(text) and not r.error and side in text and other not in text
        vision_ok &= bool(good)
        img_prompt.append(r.prompt_tokens)
        out["cost_usd"] += r.cost_usd
        out["calls"][side] = {"ok": bool(good), "answer": text[:60], "latency_s": round(r.latency_s, 2),
                              "prompt_tokens": r.prompt_tokens, "completion_tokens": r.completion_tokens, "error": r.error}
    out["tool_ok"] = ok
    out["vision_ok"] = vision_ok
    out["track"] = "vision" if (vision_ok and ok) else ("text" if ok else "fail")
    img_tokens = max(0, (max(img_prompt) if img_prompt else 0) - 40)
    tool = out["calls"]["tool"]
    out_tokens = max(tool["completion_tokens"], 120)
    per_turn_in = BASE_PROMPT_TOKENS + (2 * img_tokens if out["track"] == "vision" else 600)
    per_turn = (per_turn_in * spec.price_in + out_tokens * spec.price_out) / 1e6
    out["est_image_tokens"] = img_tokens
    out["est_cost_per_run_usd"] = round(per_turn * TURNS_PER_RUN, 4)
    lat = [c["latency_s"] for c in out["calls"].values() if not c.get("error")]
    out["median_latency_s"] = sorted(lat)[len(lat) // 2] if lat else None
    out["cost_usd"] = round(out["cost_usd"], 6)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--only", default="", help="substring filter on id or label")
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    specs = [s for s in load_models().values() if args.only.lower() in (s.id + s.label).lower()]
    client = GMIClient()
    print(f"Probing {len(specs)} models ...")
    with ThreadPoolExecutor(args.workers) as ex:
        results = list(ex.map(lambda s: probe_model(client, s), specs))
    RESULTS.mkdir(exist_ok=True)
    path = RESULTS / f"probe_{time.strftime('%Y-%m-%d')}.json"
    if path.exists():  # merge: keep earlier models probed today, replace re-probed ones
        old = {r["id"]: r for r in json.loads(path.read_text())}
        old.update({r["id"]: r for r in results})
        path.write_text(json.dumps(list(old.values()), indent=2))
    else:
        path.write_text(json.dumps(results, indent=2))
    print(f"\n{'model':<44}{'tool':>5}{'vision':>7}{'track':>8}{'lat s':>7}{'img tok':>8}{'$/run est':>10}")
    for r in sorted(results, key=lambda r: (r["track"] == "fail", r["est_cost_per_run_usd"])):
        print(f"{r['id']:<44}{'ok' if r['tool_ok'] else '-':>5}{'ok' if r['vision_ok'] else '-':>7}{r['track']:>8}"
              f"{(r['median_latency_s'] or 0):>7.1f}{r['est_image_tokens']:>8}{r['est_cost_per_run_usd']:>10.3f}")
        for name, c in r["calls"].items():
            if c.get("error"):
                print(f"    {name}: {c['error'][:150]}")
    total = sum(r["cost_usd"] for r in results)
    print(f"\nProbe spent about ${total:.4f}. Saved {path}")


if __name__ == "__main__":
    main()
