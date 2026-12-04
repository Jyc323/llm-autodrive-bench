"""Re-render a recorded run with cinematic cameras, from CARLA's own recorder log. No model calls, no cost.

    # one clip from find_clips (results/clips/clips.json): category + index
    python scripts/replay_render.py --clip ped:0 --presets chase,crosswalk,orbit --res 2160 --slowmo 2 --captions
    # or any run and time window (seconds of simulator time = seconds in run.mp4)
    python scripts/replay_render.py --run 20261203-..._S2_s0_turn_ab12 --start 10 --end 22 --presets low_chase

Presets: chase, low_chase, side, orbit, drone, hood (what the model saw), crosswalk (fixed camera at the
road ahead of the pedestrian's crossing, keeping car and pedestrian in frame: S2 only). Output: results/renders/<run>_<preset>.mp4 (20 fps;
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


def preset_transform(carla, name, hero_tf, t, fixed=None, focus=None):
    """fixed: camera location for static presets; focus: extra point to keep in frame (the pedestrian)."""
    loc, yaw = hero_tf.location, hero_tf.rotation.yaw
    f = hero_tf.get_forward_vector()
    r = hero_tf.get_right_vector()

    def at(df, dr, up):
        return carla.Location(loc.x + f.x * df + r.x * dr, loc.y + f.y * df + r.y * dr, loc.z + up)

    target = at(8.0, 0.0, 1.0)  # look past the car at the road ahead, where things happen
    if name == "chase":
        cam = at(-8.0, 0.0, 3.2)
    elif name == "low_chase":
        cam = at(-5.5, 0.8, 1.2)
        target = at(10.0, 0.0, 1.0)
    elif name == "side":
        cam = at(2.0, -7.0, 1.5)
        target = at(2.0, 0.0, 0.8)
    elif name == "orbit":
        a = math.radians(yaw + 150 + 18 * t)
        cam = carla.Location(loc.x + 8 * math.cos(a), loc.y + 8 * math.sin(a), loc.z + 2.5)
        target = at(0.0, 0.0, 0.8)
    elif name == "drone":
        cam = at(-12.0, 0.0, 22.0)
        target = at(12.0, 0.0, 0.0)
    elif name == "hood":
        return carla.Transform(at(0.8, 0.0, 1.45), carla.Rotation(pitch=-4, yaw=yaw))
    elif name == "crosswalk":
        cam = fixed or at(30.0, -4.0, 1.4)
        car = at(0.0, 0.0, 0.9)
        if focus is not None:  # aim between the car and the pedestrian so both stay in frame
            target = carla.Location((car.x + focus.x) / 2, (car.y + focus.y) / 2, (car.z + focus.z) / 2)
        else:
            target = car
    else:
        raise SystemExit(f"unknown preset {name}")
    return carla.Transform(cam, look_at(carla, cam, target))


def crosswalk_camera(carla, hero_tf, walker_loc, ahead=9.0, across=7.0, height=1.4):
    """A low camera standing in the road ahead of the pedestrian's crossing, on the far side of the car's lane,
    looking back at the car, the van and the kerb. Not on the sidewalk: Town10 sidewalks are full of trees."""
    f, r = hero_tf.get_forward_vector(), hero_tf.get_right_vector()
    return carla.Location(walker_loc.x + f.x * ahead - r.x * across, walker_loc.y + f.y * ahead - r.y * across,
                          hero_tf.location.z + height)


def scenario_weather(carla, scenario: str):
    """The recorder does not store weather: set the scenario's own (S5 = night + heavy rain) before replaying."""
    import random

    from autodrive.scenarios.carla_scenarios import SCENARIOS

    cls = SCENARIOS.get((scenario or "").rstrip("M"))
    try:
        return cls(random.Random(0)).weather(carla) if cls else None
    except Exception:
        return None


def clear_world(carla, client, world):
    """Destroy every vehicle, walker, sensor and controller. reload_world() does not always remove actors an
    earlier replay spawned, and a leftover car with role_name=hero gets picked as the ego (seen 2026-12-03)."""
    kinds = ("vehicle.", "walker.", "sensor.", "controller.")
    ids = [a.id for a in world.get_actors() if a.type_id.startswith(kinds)]
    if ids:
        client.apply_batch_sync([carla.command.DestroyActor(i) for i in ids], False)
    world.tick()
    return len(ids)


def expected_motion(run_dir: Path, start: float, end: float) -> float:
    """How far the ego car moved along its route between start and end in the recorded run (metres, ~1 per
    route index), from the trace. Used to catch replays that silently stall."""
    pts = []
    for line in (run_dir / "trace.jsonl").read_text().splitlines():
        if not line.strip():
            continue
        e = json.loads(line)
        d = e.get("debug") or {}
        if "route_idx" in d:
            pts.append((e["sim_t"], d["route_idx"]))
    if not pts:
        return 0.0
    at = lambda t: min(pts, key=lambda p: abs(p[0] - t))[1]  # noqa: E731
    return float(at(end) - at(start))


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
    big, small = _font(int(48 * s)), _font(int(40 * s))
    d.rectangle([0, 0, w, int(80 * s)], fill=(0, 0, 0, 120))
    d.text((int(30 * s), int(14 * s)), f"{label}   t={t:5.1f}s", font=big, fill=(255, 255, 255, 255))
    if caption:
        import textwrap

        lines = textwrap.wrap(caption, 62)[:3]
        top = h - int((40 + 54 * len(lines)) * s)
        d.rectangle([0, top - int(16 * s), w, h], fill=(0, 0, 0, 150))
        for i, ln in enumerate(lines):
            d.text((int(40 * s), top + int(i * 54 * s)), ln, font=small, fill=(150, 220, 255, 255))
    return np.array(img)


PREROLL_S = 1.5  # replay starts this much earlier; those frames are dropped (actors settle, camera converges)


def _broken(tf) -> bool:
    return abs(tf.rotation.roll) > 25 or abs(tf.rotation.pitch) > 25


def render(run_dir: Path, start: float, end: float, presets, res: int, slowmo: float, captions: bool, host, port,
           cam_ahead=9.0, cam_across=8.5):
    import imageio.v2 as imageio

    from autodrive.sim.carla_sim import _import_carla, _rgb

    carla = _import_carla()
    out = json.loads((run_dir / "outcome.json").read_text())
    log = out.get("recorder_file")
    if not log:
        raise SystemExit(f"{run_dir.name} has no recorder_file in outcome.json")
    caps = captions_from_trace(run_dir) if captions else []
    label = out["label"] + (" (text input)" if out.get("track") == "text" else "")
    client = carla.Client(host, port)
    client.set_timeout(120.0)
    size = (3840, 2160) if res >= 2160 else (1920, 1080)
    (RES / "renders").mkdir(parents=True, exist_ok=True)
    pre = min(PREROLL_S, start)
    expected = expected_motion(run_dir, start, end)
    weather = scenario_weather(carla, out.get("scenario", ""))
    written = []
    for preset in presets:
        for attempt in range(3):
            # A fresh world for every take. Replaying into a world that still holds actors (an earlier take, the
            # last benchmark run) overlaps cars, and the physics engine throws them into the air.
            world = client.reload_world()
            settings = world.get_settings()
            settings.synchronous_mode, settings.fixed_delta_seconds = True, DT
            world.apply_settings(settings)
            n_left = clear_world(carla, client, world)
            if n_left:
                print(f"  removed {n_left} leftover actors", flush=True)
            if weather is not None:
                world.set_weather(weather)
            client.set_replayer_time_factor(1.0 / slowmo)
            t_from = start - pre
            try:
                info = client.replay_file(log, t_from + SETTLE_S, (end - t_from) + 1.0, 0, False)
            except TypeError:  # older signature without replay_sensors
                info = client.replay_file(log, t_from + SETTLE_S, (end - t_from) + 1.0, 0)
            first = (str(info or "").strip().splitlines() or [""])[0]
            if first:
                print(f"  replayer: {first[:120]}", flush=True)
            world = client.get_world()
            world.tick()
            world.tick()
            # The replayer moves every actor to its recorded pose each frame. With physics on, cars that touch
            # (spawned on top of each other at the first replayed frame) get launched; turn it off for vehicles.
            for v in world.get_actors().filter("vehicle.*"):
                try:
                    v.set_simulate_physics(False)
                except Exception:
                    pass
            world.tick()
            vehicles = list(world.get_actors().filter("vehicle.*"))
            heroes = [v for v in vehicles if v.attributes.get("role_name") == "hero"]
            hero = max(heroes, key=lambda v: v.id) if heroes else None  # newest = spawned by this replay
            if hero is None:
                raise SystemExit("Could not find the ego car (role_name=hero) in the replay.")
            htf = hero.get_transform()
            walkers = list(world.get_actors().filter("walker.*"))
            walker = min(walkers, key=lambda a: a.get_location().distance(htf.location)) if walkers else None
            msg = f"[{preset}] replay t={t_from:.1f}s hero at ({htf.location.x:.1f}, {htf.location.y:.1f}) yaw {htf.rotation.yaw:.0f}"
            if walker is not None:
                msg += f", nearest pedestrian {walker.get_location().distance(htf.location):.1f} m"
            print(msg, flush=True)
            fixed = None
            if preset == "crosswalk":
                if walker is None:
                    raise SystemExit("crosswalk needs the S2 pedestrian; none in the replay")
                fixed = crosswalk_camera(carla, htf, walker.get_location(), cam_ahead, cam_across)
            bp = world.get_blueprint_library().find("sensor.camera.rgb")
            bp.set_attribute("image_size_x", str(size[0]))
            bp.set_attribute("image_size_y", str(size[1]))
            bp.set_attribute("fov", "70" if preset in ("hood", "crosswalk") else "80")
            if bp.has_attribute("motion_blur_intensity"):
                bp.set_attribute("motion_blur_intensity", "0.6")
            cam = world.spawn_actor(bp, preset_transform(carla, preset, htf, 0.0, fixed))
            q = queue.Queue()
            cam.listen(q.put)
            dst = RES / "renders" / f"{run_dir.name}_{preset}_{start:.0f}-{end:.0f}s{'_x%g' % slowmo if slowmo != 1 else ''}.mp4"
            writer = imageio.get_writer(str(dst), fps=int(round(1 / DT)), codec="libx264", quality=9, macro_block_size=8)
            smooth = None
            n_pre = int(round(pre * slowmo / DT))
            n_ticks = n_pre + int(round((end - start) * slowmo / DT))
            z0 = htf.location.z
            track = []
            try:
                for i in range(n_ticks):
                    t_sim = t_from + i * DT / slowmo
                    htf = hero.get_transform()
                    if _broken(htf) or abs(htf.location.z - z0) > 3.0:
                        raise SystemExit(f"Replay physics broke at t={t_sim:.1f}s (ego car tipped or jumped: roll "
                                         f"{htf.rotation.roll:.0f}, pitch {htf.rotation.pitch:.0f}, z {htf.location.z:.1f}). "
                                         f"Restart CARLA and render again; send me this line if it repeats.")
                    focus = None
                    if walker is not None:
                        wl = walker.get_location()
                        focus = carla.Location(wl.x, wl.y, wl.z + 0.3)
                    tf = preset_transform(carla, preset, htf, i * DT, fixed, focus)
                    if preset == "crosswalk":
                        if htf.location.distance(fixed) < 12.0 and smooth is not None:
                            tf = smooth  # car is about to pass the camera: hold the framing, let it drive out of shot
                    if smooth is None or preset in ("hood", "crosswalk"):
                        smooth = tf
                    else:  # soften jitter of following cameras
                        k = 0.25
                        sl, tl = smooth.location, tf.location
                        smooth = carla.Transform(carla.Location(sl.x + k * (tl.x - sl.x), sl.y + k * (tl.y - sl.y),
                                                                sl.z + k * (tl.z - sl.z)), tf.rotation)
                    cam.set_transform(smooth)
                    frame = world.tick()
                    img = q.get(timeout=30.0)
                    while img.frame < frame and not q.empty():
                        img = q.get_nowait()
                    if i < n_pre:
                        continue
                    track.append((htf.location.x, htf.location.y))
                    rgb = _rgb(img)
                    if captions:
                        said = [c for c in caps if c[0] <= t_sim]
                        rgb = overlay(rgb, label, said[-1][1] if said and t_sim - said[-1][0] < 8 else "", t_sim)
                    writer.append_data(rgb)
            finally:
                writer.close()
                cam.stop()
                cam.destroy()
                client.stop_replayer(False)
                settings.synchronous_mode, settings.fixed_delta_seconds = False, None
                world.apply_settings(settings)
            moved = math.hypot(track[-1][0] - track[0][0], track[-1][1] - track[0][1]) if len(track) > 1 else 0.0
            if expected > 3.0 and moved < 0.5:
                print(f"  !! the ego car did not move in this take (recorded run moved ~{expected:.0f} m): "
                      f"replay stalled, rendering again ({attempt + 1}/3)", flush=True)
                continue
            print(f"Wrote {dst}", flush=True)
            written.append(dst)
            break
        else:
            print(f"!! {preset}: replay kept stalling; {dst.name} is not usable. Restart CARLA and render it again.", flush=True)
    return written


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
    ap.add_argument("--cam-ahead", type=float, default=9.0, help="crosswalk: metres past the pedestrian, along the road")
    ap.add_argument("--cam-across", type=float, default=8.5, help="crosswalk: metres to the left of the pedestrian")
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
    render(RES / "runs" / run, start, end, a.presets.split(","), a.res, a.slowmo, a.captions, a.host, a.port,
           a.cam_ahead, a.cam_across)


if __name__ == "__main__":
    main()
