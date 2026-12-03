"""Re-render a recorded run with cinematic cameras, from CARLA's own recorder log. No model calls, no cost.

    # one clip from find_clips (results/clips/clips.json): category + index
    python scripts/replay_render.py --clip ped:0 --presets chase,crosswalk,orbit --res 2160 --slowmo 2 --captions
    # or any run and time window (seconds of simulator time = seconds in run.mp4)
    python scripts/replay_render.py --run 20261203-..._S2_s0_turn_ab12 --start 10 --end 22 --presets low_chase

Presets: chase, low_chase, side, orbit, drone, hood (what the model saw), crosswalk (fixed camera at the
pedestrian's kerb, tracking the car: S2 only). Output: results/renders/<run>_<preset>.mp4 (20 fps;
--slowmo 2 plays at half speed).
Needs: the CARLA server that recorded the run (it keeps the .log in its own Saved folder), same CARLA version.
"""

import argparse
import json
import math
import queue
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
RES = ROOT / "results"
SETTLE_S = 0.5  # the recorder starts 10 ticks (0.5 s) before simulator time 0
DT = 0.05


def look_at(carla, cam, target):
    dx, dy, dz = target.x - cam.x, target.y - cam.y, target.z - cam.z
    yaw = math.degrees(math.atan2(dy, dx))
    pitch = math.degrees(math.atan2(dz, math.hypot(dx, dy)))
    return carla.Rotation(pitch=pitch, yaw=yaw)


def preset_transform(carla, name, hero_tf, t, fixed=None):
    loc, yaw = hero_tf.location, hero_tf.rotation.yaw
    f = hero_tf.get_forward_vector()
    r = hero_tf.get_right_vector()
    target = carla.Location(loc.x, loc.y, loc.z + 1.0)

    def at(df, dr, up):
        return carla.Location(loc.x + f.x * df + r.x * dr, loc.y + f.y * df + r.y * dr, loc.z + up)

    if name == "chase":
        cam = at(-7.0, 0.0, 2.8)
    elif name == "low_chase":
        cam = at(-5.0, 0.6, 1.0)
    elif name == "side":
        cam = at(1.0, -6.5, 1.4)
    elif name == "orbit":
        a = math.radians(yaw + 150 + 18 * t)
        cam = carla.Location(loc.x + 8 * math.cos(a), loc.y + 8 * math.sin(a), loc.z + 2.5)
    elif name == "drone":
        cam = at(-12.0, 0.0, 22.0)
        target = at(10.0, 0.0, 0.0)
    elif name == "hood":
        return carla.Transform(at(0.8, 0.0, 1.45), carla.Rotation(pitch=-4, yaw=yaw))
    elif name == "crosswalk":
        cam = fixed or at(30.0, 4.0, 1.6)
    else:
        raise SystemExit(f"unknown preset {name}")
    return carla.Transform(cam, look_at(carla, cam, target))


def captions_from_trace(run_dir: Path):
    caps = []
    for line in (run_dir / "trace.jsonl").read_text().splitlines():
        e = json.loads(line)
        if e["kind"] == "model":
            text = ((e.get("message") or {}).get("content") or "").strip()
            if text:
                caps.append((e["sim_t"], text))
        elif e["kind"] == "tool" and e["name"] in ("set_motion", "stop_now") and (e.get("args") or {}).get("reason"):
            caps.append((e["sim_t"], e["args"]["reason"]))
    return caps


def overlay(rgb, label, caption, t):
    from PIL import Image, ImageDraw

    from autodrive.render.video import _font

    img = Image.fromarray(rgb)
    d = ImageDraw.Draw(img, "RGBA")
    w, h = img.size
    s = h / 1080
    big, small = _font(int(40 * s)), _font(int(30 * s))
    d.rectangle([0, 0, w, int(70 * s)], fill=(0, 0, 0, 120))
    d.text((int(30 * s), int(14 * s)), f"{label}   t={t:5.1f}s", font=big, fill=(255, 255, 255, 255))
    if caption:
        import textwrap

        lines = textwrap.wrap(caption, 70)[:3]
        top = h - int((40 + 42 * len(lines)) * s)
        d.rectangle([0, top - int(16 * s), w, h], fill=(0, 0, 0, 140))
        for i, ln in enumerate(lines):
            d.text((int(40 * s), top + int(i * 42 * s)), ln, font=small, fill=(150, 220, 255, 255))
    return np.array(img)


def render(run_dir: Path, start: float, end: float, presets, res: int, slowmo: float, captions: bool, host, port):
    import imageio.v2 as imageio

    from autodrive.sim.carla_sim import _import_carla, _rgb

    carla = _import_carla()
    out = json.loads((run_dir / "outcome.json").read_text())
    log = out.get("recorder_file")
    if not log:
        raise SystemExit(f"{run_dir.name} has no recorder_file in outcome.json")
    caps = captions_from_trace(run_dir) if captions else []
    client = carla.Client(host, port)
    client.set_timeout(120.0)
    size = (3840, 2160) if res >= 2160 else (1920, 1080)
    (RES / "renders").mkdir(parents=True, exist_ok=True)
    for preset in presets:
        world = client.get_world()
        settings = world.get_settings()
        settings.synchronous_mode, settings.fixed_delta_seconds = True, DT
        world.apply_settings(settings)
        client.set_replayer_time_factor(1.0 / slowmo)
        try:
            client.replay_file(log, start + SETTLE_S, (end - start) + 1.0, 0, False)
        except TypeError:  # older signature without replay_sensors
            client.replay_file(log, start + SETTLE_S, (end - start) + 1.0, 0)
        world = client.get_world()
        for _ in range(3):
            world.tick()
        vehicles = list(world.get_actors().filter("vehicle.*"))
        hero = next((v for v in vehicles if v.attributes.get("role_name") == "hero"), None)
        if hero is None:
            raise SystemExit("Could not find the ego car (role_name=hero) in the replay.")
        fixed = None
        if preset == "crosswalk":
            walkers = list(world.get_actors().filter("walker.*"))
            if walkers:
                w = min(walkers, key=lambda a: a.get_location().distance(hero.get_location()))
                wl = w.get_location()
                fixed = carla.Location(wl.x, wl.y, wl.z + 0.7)
        bp = world.get_blueprint_library().find("sensor.camera.rgb")
        bp.set_attribute("image_size_x", str(size[0]))
        bp.set_attribute("image_size_y", str(size[1]))
        bp.set_attribute("fov", "70" if preset in ("hood", "crosswalk") else "80")
        if bp.has_attribute("motion_blur_intensity"):
            bp.set_attribute("motion_blur_intensity", "0.6")
        cam = world.spawn_actor(bp, preset_transform(carla, preset, hero.get_transform(), 0.0, fixed))
        q = queue.Queue()
        cam.listen(q.put)
        dst = RES / "renders" / f"{run_dir.name}_{preset}_{start:.0f}-{end:.0f}s{'_x%g' % slowmo if slowmo != 1 else ''}.mp4"
        writer = imageio.get_writer(str(dst), fps=int(round(1 / DT)), codec="libx264", quality=9, macro_block_size=8)
        smooth = None
        n_ticks = int(round((end - start) * slowmo / DT))
        try:
            for i in range(n_ticks):
                t_sim = start + i * DT / slowmo
                tf = preset_transform(carla, preset, hero.get_transform(), i * DT, fixed)
                if smooth is None or preset in ("hood", "crosswalk"):
                    smooth = tf
                else:  # soften jitter of following cameras
                    k = 0.25
                    sl = smooth.location
                    tl = tf.location
                    smooth = carla.Transform(carla.Location(sl.x + k * (tl.x - sl.x), sl.y + k * (tl.y - sl.y), sl.z + k * (tl.z - sl.z)), tf.rotation)
                cam.set_transform(smooth)
                frame = world.tick()
                img = q.get(timeout=30.0)
                while img.frame < frame and not q.empty():
                    img = q.get_nowait()
                rgb = _rgb(img)
                if captions:
                    said = [c for c in caps if c[0] <= t_sim]
                    rgb = overlay(rgb, out["label"], said[-1][1] if said and t_sim - said[-1][0] < 8 else "", t_sim)
                writer.append_data(rgb)
        finally:
            writer.close()
            cam.stop()
            cam.destroy()
            client.stop_replayer(False)
            settings.synchronous_mode, settings.fixed_delta_seconds = False, None
            world.apply_settings(settings)
        print(f"Wrote {dst}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clip", help="category:index from results/clips/clips.json, e.g. ped:0")
    ap.add_argument("--run", help="run folder name under results/runs")
    ap.add_argument("--start", type=float)
    ap.add_argument("--end", type=float)
    ap.add_argument("--presets", default="chase")
    ap.add_argument("--res", type=int, default=1080, choices=[1080, 2160])
    ap.add_argument("--slowmo", type=float, default=1.0)
    ap.add_argument("--captions", action="store_true", help="overlay the model's own words")
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    a = ap.parse_args()
    if a.clip:
        cat, idx = a.clip.split(":")
        c = json.loads((RES / "clips" / "clips.json").read_text())[cat][int(idx)]
        run, start, end = c["run_id"], c["start_s"], c["end_s"]
    else:
        if not (a.run and a.start is not None and a.end is not None):
            raise SystemExit("give --clip, or --run with --start and --end")
        run, start, end = a.run, a.start, a.end
    start = a.start if a.start is not None else start
    end = a.end if a.end is not None else end
    render(RES / "runs" / run, start, end, a.presets.split(","), a.res, a.slowmo, a.captions, a.host, a.port)


if __name__ == "__main__":
    main()
