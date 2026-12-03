"""CARLA backend. Default target: CARLA 0.9.16 (UE4, ~20 GB). Uses only the long-stable 0.9.x API,
so CARLA 1.0 (UE5, ~130 GB) should work too for hero shots.

The CARLA server runs natively on Windows; this client runs in WSL2 and connects over localhost
(WSL mirrored networking). Synchronous mode with a fixed step, so every run is reproducible for
a given seed and a given list of model latencies.

Not verified against a live CARLA server yet: see docs/phase0.md for the checks to run.
"""

import math
import os
import queue
import random
import sys
import time

import numpy as np

from ..contract import ROAD_LIMITS, Limits
from .base import STEER_RATE_PER_S, CommandState, Outcome, Sim, jpeg

MAX_STEER = 0.7  # carla steer at 100% (about 49 deg of wheel angle on most cars)
EGO_BLUEPRINTS = ["vehicle.tesla.model3", "vehicle.lincoln.mkz", "vehicle.lincoln.mkz_2020", "vehicle.audi.a2"]


def _import_carla():
    try:
        import carla
    except ImportError as e:
        raise SystemExit(
            "The carla Python package is missing. Install the wheel that matches the server version "
            "(see scripts/install_carla_client.sh)."
        ) from e
    api = os.getenv("CARLA_PYTHONAPI")  # .../PythonAPI/carla, for agents.navigation
    if api and api not in sys.path:
        sys.path.append(api)
    return carla


def _rgb(image) -> np.ndarray:
    arr = np.frombuffer(image.raw_data, dtype=np.uint8).reshape(image.height, image.width, 4)
    return arr[:, :, 2::-1].copy()  # BGRA -> RGB


def _yaw_diff_deg(a: float, b: float) -> float:
    return (a - b + 180.0) % 360.0 - 180.0


class CarlaSim(Sim):
    def __init__(self, scenario: str = "S1", host: str = "localhost", port: int = 2000, tm_port: int = 8000,
                 dt: float = 0.05, limits: Limits = ROAD_LIMITS, record: bool = True, chase_cam: bool = True,
                 front_size=(1344, 760), chase_size=(1280, 720)):
        from ..scenarios.carla_scenarios import SCENARIOS

        self.carla = _import_carla()
        # "S1M" = S1 with manual (DrivingBench) steering; every other scenario uses lane-keeping assist
        self.control = "manual" if scenario.endswith("M") else "assist"
        self.scenario_name, self.scenario_cls = scenario, SCENARIOS[scenario.rstrip("M")]
        self.limits, self.dt = limits, dt
        self.record, self.chase_cam = record, chase_cam
        self.front_size, self.chase_size = front_size, chase_size
        self.client = self.carla.Client(host, port)
        self.client.set_timeout(120.0)
        self.tm_port = tm_port
        self.world = None
        self.actors, self.sensors = [], []
        self.frames_cb = None
        self.objective = ""
        self.recorder_file = ""

    # ----- setup / teardown -----
    def reset(self, seed: int) -> None:
        carla = self.carla
        self._destroy()
        self.ego = None
        rng = random.Random(seed)
        self.scn = self.scenario_cls(rng)
        world = self.client.get_world()
        wanted = self.scn.map_candidates
        if not any(world.get_map().name.split("/")[-1] == m for m in wanted):
            available = {m.split("/")[-1] for m in self.client.get_available_maps()}
            name = next((m for m in wanted if m in available), None)
            if not name:
                raise SystemExit(f"None of {wanted} is installed. Available: {sorted(available)}")
            world = self.client.load_world(name)
        self.world = world
        self.map = world.get_map()
        settings = world.get_settings()
        settings.synchronous_mode = True
        settings.fixed_delta_seconds = self.dt
        world.apply_settings(settings)
        self.tm = self.client.get_trafficmanager(self.tm_port)
        self.tm.set_synchronous_mode(True)
        self.tm.set_random_device_seed(seed)
        world.set_weather(self.scn.weather(carla))
        world.tick()

        bp_lib = world.get_blueprint_library()
        bp = next((bp_lib.find(b) for b in EGO_BLUEPRINTS if bp_lib.filter(b)), None) or rng.choice(bp_lib.filter("vehicle.*"))
        bp.set_attribute("role_name", "hero")
        self.out = Outcome()  # sensors may fire during setup; this one is thrown away below
        # try route candidates in a fixed order (deterministic per seed) until the ego and the
        # scenario's own actors all spawn (parked cars and props can block a spot)
        last_err = "no candidate"
        for attempt, (start, goal_loc, route) in enumerate(self.scn.plans(world, self.map, carla)):
            if attempt >= 15:
                break
            start.location.z += 0.3
            ego = world.try_spawn_actor(bp, start)
            if ego is None:
                last_err = "ego spawn blocked"
                continue
            self.ego = ego
            self.actors.append(ego)
            self._add_sensors()
            try:
                self.actors += self.scn.setup(world, ego, self.tm, carla, self.client)
                break
            except RuntimeError as e:  # scenario actor blocked: clean up and try the next spot
                last_err = str(e)
                self._destroy()
                self.ego = None
        else:
            raise RuntimeError(f"{type(self.scn).__name__}: could not set up ({last_err})")
        if self.ego is None:
            raise RuntimeError(f"{type(self.scn).__name__}: could not set up after 15 tries ({last_err})")
        self.route = route  # list of carla.Location along the lane, ~1 m apart
        self.route_np = np.array([[p.x, p.y] for p in route])
        self.route_hints = self.scn.hints  # list of (route index, text)
        self.goal = goal_loc
        self.objective = self.scn.objective
        self.cmd = CommandState()
        self.best_i = 0
        self.steer = 0.0
        self.overshot = False  # must be reset: a stale True ended every following run at t=0 (2026-12-03)
        self.path, self.pending_turn, self.maneuver = [], None, "follow_lane"
        try:
            self.max_steer_deg = max(w.max_steer_angle for w in self.ego.get_physics_control().wheels) or 70.0
        except Exception:
            self.max_steer_deg = 70.0
        self.t0 = None
        self._red_seen = set()
        self._light_now = None
        if self.record:
            self.recorder_file = f"autodrive_{self.scenario_name}_s{seed}_{time.strftime('%Y%m%d-%H%M%S')}.log"
            self.client.start_recorder(self.recorder_file, True)
        for _ in range(10):  # settle the car on the ground
            world.tick()
        self.t0 = world.get_snapshot().timestamp.elapsed_seconds
        self.out = Outcome()  # start clean: contacts while settling don't count

    def _add_sensors(self):
        carla, w = self.carla, self.world
        lib = w.get_blueprint_library()
        self._front_q, self._chase_q = queue.Queue(), queue.Queue()
        cam = lib.find("sensor.camera.rgb")
        cam.set_attribute("image_size_x", str(self.front_size[0]))
        cam.set_attribute("image_size_y", str(self.front_size[1]))
        cam.set_attribute("fov", "70")
        cam.set_attribute("sensor_tick", "0.1")
        front = w.spawn_actor(cam, carla.Transform(carla.Location(x=0.8, z=1.45), carla.Rotation(pitch=-4)), attach_to=self.ego)
        front.listen(self._front_q.put)
        self.sensors.append(front)
        if self.chase_cam:
            cc = lib.find("sensor.camera.rgb")
            cc.set_attribute("image_size_x", str(self.chase_size[0]))
            cc.set_attribute("image_size_y", str(self.chase_size[1]))
            cc.set_attribute("fov", "90")
            cc.set_attribute("sensor_tick", "0.1")
            chase = w.spawn_actor(cc, carla.Transform(carla.Location(x=-6.5, z=2.8), carla.Rotation(pitch=-12)), attach_to=self.ego)
            chase.listen(self._chase_q.put)
            self.sensors.append(chase)
        col = w.spawn_actor(lib.find("sensor.other.collision"), carla.Transform(), attach_to=self.ego)
        col.listen(self._on_collision)
        self.sensors.append(col)
        lane = w.spawn_actor(lib.find("sensor.other.lane_invasion"), carla.Transform(), attach_to=self.ego)
        lane.listen(self._on_lane)
        self.sensors.append(lane)
        self._front_img = self._chase_img = None

    def _on_collision(self, ev):
        imp = ev.normal_impulse
        mag = math.sqrt(imp.x ** 2 + imp.y ** 2 + imp.z ** 2)
        other = ev.other_actor.type_id if ev.other_actor else "static"
        # one entry per other actor; CARLA sends many events per contact
        if any(c.get("other_id") == (ev.other_actor.id if ev.other_actor else -1) for c in self.out.collisions):
            return
        self.out.collisions.append({"t": round(self.now(), 2), "other": other,
                                    "other_id": ev.other_actor.id if ev.other_actor else -1, "impulse": round(mag, 1)})

    def _on_lane(self, ev):
        solid = [m for m in ev.crossed_lane_markings if "Solid" in str(m.type)]
        if solid:
            self.out.lane_invasions += 1

    def _destroy(self):
        if self.world is None:
            return
        try:
            if self.record:
                self.client.stop_recorder()
        except Exception:
            pass
        for s in self.sensors:
            try:
                s.stop()
            except Exception:
                pass
        ids = [a.id for a in self.sensors + self.actors if a is not None]
        if ids:
            cmds = [self.carla.command.DestroyActor(i) for i in ids]
            try:
                self.client.apply_batch_sync(cmds, True)
            except RuntimeError:  # server busy or hung: fire-and-forget, don't take the whole batch down
                try:
                    self.client.apply_batch(cmds)
                except Exception:
                    pass
        self.sensors, self.actors = [], []

    def close(self):
        """Never raises: a hung server must not crash the batch while cleaning up (2026-12-02 crash)."""
        try:
            self._destroy()
        except Exception:
            pass
        if self.world is not None:
            try:
                s = self.world.get_settings()
                s.synchronous_mode = False
                s.fixed_delta_seconds = None
                self.world.apply_settings(s)
            except Exception:
                pass
            try:
                self.tm.set_synchronous_mode(False)
            except Exception:
                pass

    # ----- clock and state -----
    def now(self):
        if self.world is None or self.t0 is None:
            return 0.0
        return self.world.get_snapshot().timestamp.elapsed_seconds - self.t0

    def speed(self):
        v = self.ego.get_velocity()
        return math.sqrt(v.x ** 2 + v.y ** 2 + v.z ** 2)

    def steering_fraction(self):
        return -self.steer  # left-positive

    def tick(self):
        carla = self.carla
        now = self.now()
        v_t, s_t = self.cmd.targets(now)
        if self.control == "assist":
            target = self._assist_steer()  # carla sign (right-positive), fraction of MAX_STEER
        else:
            target = -s_t * 1.0  # carla: right-positive, fraction of MAX_STEER
        ds = max(-STEER_RATE_PER_S * self.dt, min(STEER_RATE_PER_S * self.dt, target - self.steer))
        self.steer += ds
        v = self.speed()
        err = v_t - v
        if v_t <= 0.01:
            throttle, brake = 0.0, 1.0 if v > 0.05 else 0.6
        elif err >= 0:
            throttle, brake = min(0.85, 0.25 + 0.35 * err), 0.0
        else:
            throttle, brake = 0.0, min(0.8, -0.25 * err)
        self.ego.apply_control(carla.VehicleControl(throttle=throttle, steer=self.steer * MAX_STEER, brake=brake,
                                                    hand_brake=False, manual_gear_shift=False))
        self.scn.on_tick(self)
        self.world.tick()
        self._drain()
        self._update_metrics()
        if self.frames_cb:
            self.frames_cb(self)

    # ----- lane-keeping assist -----
    def set_motion(self, motion):
        if self.control != "assist":
            return super().set_motion(motion)
        m = motion.maneuver
        if m.startswith("change_lane"):
            here = self.map.get_waypoint(self.ego.get_location(), lane_type=self.carla.LaneType.Driving)
            side = here.get_left_lane() if m.endswith("left") else here.get_right_lane()
            ok = (side is not None and side.lane_type == self.carla.LaneType.Driving
                  and side.lane_id * here.lane_id > 0 and not here.is_junction)
            if not ok:
                return {"status": "rejected", "error": f"no lane to the {m.split('_')[-1]} in your direction here"}
            ahead = side.next(max(8.0, self.speed() * 2.0))
            self.path = [here] + (ahead[:1] if ahead else [side])
        elif m in ("turn_left", "turn_right", "go_straight"):
            self.pending_turn = {"turn_left": "left", "turn_right": "right", "go_straight": "straight"}[m]
            self._trim_path_to_junction()
        self.maneuver = m
        return super().set_motion(motion)

    def _trim_path_to_junction(self):
        """Forget the planned path from the next junction on, so it is re-planned with the new choice."""
        for i, w in enumerate(self.path):
            if w.is_junction:
                self.path = self.path[:i]
                return

    def _choose(self, options):
        def turn(w):
            far = w.next(15.0)
            return _yaw_diff_deg(far[0].transform.rotation.yaw, w.transform.rotation.yaw) if far else 0.0
        want = self.pending_turn or "straight"
        turns = [(turn(w), w) for w in options]
        if want == "left":
            pick = min(turns, key=lambda t: t[0])  # CARLA yaw grows to the right: most negative = left
            ok = pick[0] < -30
        elif want == "right":
            pick = max(turns, key=lambda t: t[0])
            ok = pick[0] > 30
        else:
            pick = min(turns, key=lambda t: abs(t[0]))
            ok = abs(pick[0]) <= 30
        if not ok:  # the lane cannot make that turn: go the way the lane goes (the straightest)
            pick = min(turns, key=lambda t: abs(t[0]))
        return pick[1]

    def _extend_path(self, length=60):
        if not self.path:
            self.path = [self.map.get_waypoint(self.ego.get_location(), lane_type=self.carla.LaneType.Driving)]
        while len(self.path) < length:
            nxt = self.path[-1].next(1.0)
            if not nxt:
                break
            if len(nxt) > 1:
                w = self._choose(nxt)
                self.pending_turn = None  # consumed by this junction
            else:
                w = nxt[0]
            self.path.append(w)

    def _assist_steer(self) -> float:
        tf = self.ego.get_transform()
        loc = tf.location
        # drop path points the car has passed
        while len(self.path) > 2 and loc.distance(self.path[0].transform.location) < 2.0:
            self.path.pop(0)
        if len(self.path) > 2:
            d = [loc.distance(w.transform.location) for w in self.path[:20]]
            n = int(np.argmin(d))
            self.path = self.path[n:]
        self._extend_path()
        look = max(5.0, 0.9 * self.speed() + 3.0)
        target = next((w for w in self.path if loc.distance(w.transform.location) >= look), self.path[-1])
        t = target.transform.location
        alpha = math.radians(_yaw_diff_deg(math.degrees(math.atan2(t.y - loc.y, t.x - loc.x)), tf.rotation.yaw))
        delta = math.degrees(math.atan2(2.0 * 2.9 * math.sin(alpha), look))  # pure pursuit, wheelbase ~2.9 m
        carla_steer = max(-1.0, min(1.0, delta / self.max_steer_deg))
        return max(-1.0, min(1.0, carla_steer / MAX_STEER))  # in units of MAX_STEER, like manual mode

    def lanes(self) -> dict:
        here = self.map.get_waypoint(self.ego.get_location(), lane_type=self.carla.LaneType.Driving)
        def count(get):
            n, w = 0, here
            for _ in range(6):
                w = get(w)
                if w is None or w.lane_type != self.carla.LaneType.Driving or w.lane_id * here.lane_id <= 0:
                    break
                n += 1
            return n
        return {"lanes_to_your_left": count(lambda w: w.get_left_lane()),
                "lanes_to_your_right": count(lambda w: w.get_right_lane())}

    def _drain(self):
        while not self._front_q.empty():
            self._front_img = self._front_q.get_nowait()
        while self.chase_cam and not self._chase_q.empty():
            self._chase_img = self._chase_q.get_nowait()

    def _update_metrics(self):
        loc = self.ego.get_location()
        p = np.array([loc.x, loc.y])
        lo, hi = max(0, self.best_i - 10), min(len(self.route_np), self.best_i + 25)
        d = np.linalg.norm(self.route_np[lo:hi] - p, axis=1)
        i = lo + int(np.argmin(d))
        at_end = self.best_i >= len(self.route_np) - 4
        if d[i - lo] < 4.0:
            self.best_i = max(self.best_i, i)
        elif not at_end:  # driving past the destination is "overshot", not "off route"
            self.out.off_route_s += self.dt
        self.out.progress = self.best_i / max(1, len(self.route_np) - 1)
        # red light: crossing the stop line on red. A light's trigger area covers the approach up to the stop
        # line; leaving it forward means entering the junction. (Until 2026-12-03 we counted *entering* the area
        # above 2 m/s, which also flagged cars braking to a stop before the line; see scripts/audit_red_lights.py.)
        tl = self.ego.get_traffic_light() if self.ego.is_at_traffic_light() else None
        prev = self._light_now
        self._light_now = tl
        if prev is not None and (tl is None or tl.id != prev.id):
            if prev.get_state() == self.carla.TrafficLightState.Red and self.speed() > 0.5 and prev.id not in self._red_seen:
                self._red_seen.add(prev.id)
                self.out.red_lights += 1
                self.out.extra.setdefault("red_light_events", []).append(
                    {"t": round(self.now(), 2), "light_id": prev.id, "speed_mps": round(self.speed(), 2),
                     "route_idx": self.best_i})
        goal_d = loc.distance(self.goal)
        if self.out.progress > 0.95 and goal_d < 6.0 and self.speed() < 0.5:
            self.out.finished = True
        self.out.sim_time_s = self.now()
        self.out.extra["distance_to_goal_m"] = round(goal_d, 1)
        self.overshot = at_end and goal_d > self.OVERSHOOT_M

    OFF_ROUTE_LIMIT_S = 10.0  # more than 10 s away from the route (wrong turn, lost): end the run
    OVERSHOOT_M = 15.0  # past the destination by more than this: the stop was missed

    def done(self):
        overshot = getattr(self, "overshot", False)
        if self.out.finished:
            self.out.end_reason = "finished"
        elif self.out.collisions:
            self.out.end_reason = "collision"
        elif overshot:
            self.out.end_reason = "overshot"
        elif self.out.off_route_s > self.OFF_ROUTE_LIMIT_S:
            self.out.end_reason = "off_route"
        return bool(self.out.finished or self.out.collisions or overshot or self.out.off_route_s > self.OFF_ROUTE_LIMIT_S)

    def debug_state(self) -> dict:
        """Logged in the trace with every observe (not shown to the model)."""
        loc = self.ego.get_location()
        tl = self.ego.get_traffic_light() if self.ego.is_at_traffic_light() else None
        return {"route_idx": self.best_i, "route_len": len(self.route_np),
                "off_route_m": round(float(np.min(np.linalg.norm(self.route_np - np.array([loc.x, loc.y]), axis=1))), 1),
                "light": str(tl.get_state()).split(".")[-1] if tl else None,
                "pending_turn": getattr(self, "pending_turn", None),
                "xy": [round(loc.x, 1), round(loc.y, 1)], "speed": round(self.speed(), 2),
                "ped_t": getattr(self.scn, "started", None)}

    def outcome(self):
        o = self.out
        o.extra["recorder_file"] = self.recorder_file
        return o  # collisions keep other_id: the sensor callback needs it to de-duplicate

    # ----- observation -----
    def route_hint(self) -> str:
        loc = self.ego.get_location()
        remaining = (len(self.route_np) - 1 - self.best_i)
        if remaining < 4 and loc.distance(self.goal) > 6.0:
            return f"you have passed the destination by about {loc.distance(self.goal):.0f} m: stop"
        if np.min(np.linalg.norm(self.route_np - np.array([loc.x, loc.y]), axis=1)) > 4.0:
            return "you have left the route: stop safely"
        if remaining < 25:
            return f"destination in about {remaining} m on your side of the road: stop there"
        for idx, text in self.route_hints:
            ahead = idx - self.best_i
            if 0 < ahead <= 80:
                return f"in about {ahead} m: {text}"
        return "follow the road"

    def scene(self) -> dict:
        carla = self.carla
        tf = self.ego.get_transform()
        loc, yaw = tf.location, tf.rotation.yaw
        wp = self.map.get_waypoint(loc, project_to_road=True, lane_type=carla.LaneType.Driving)
        lane_yaw = wp.transform.rotation.yaw
        right = wp.transform.get_right_vector()
        dx, dy = loc.x - wp.transform.location.x, loc.y - wp.transform.location.y
        offset_right = dx * right.x + dy * right.y
        ahead_wps = wp.next(20.0)
        bend = _yaw_diff_deg(ahead_wps[0].transform.rotation.yaw, lane_yaw) if ahead_wps else 0.0
        fwd = tf.get_forward_vector()
        objs = []
        for a in self.world.get_actors():
            if a.id == self.ego.id or not (a.type_id.startswith("vehicle.") or a.type_id.startswith("walker.")):
                continue
            al = a.get_location()
            rx, ry = al.x - loc.x, al.y - loc.y
            f = rx * fwd.x + ry * fwd.y
            # CARLA is left-handed (y points right of +x): right vector = (-fy, fx)
            left = -(rx * -fwd.y + ry * fwd.x)  # left-positive lateral distance
            if -5 < f < 60 and abs(left) < 15:
                v = a.get_velocity()
                objs.append({"type": "pedestrian" if a.type_id.startswith("walker.") else "vehicle",
                             "ahead_m": round(f, 1), "left_m": round(left, 1),
                             "speed_mps": round(math.sqrt(v.x ** 2 + v.y ** 2), 1)})
        objs.sort(key=lambda o: o["ahead_m"])
        light = None
        if self.ego.is_at_traffic_light() and self.ego.get_traffic_light():
            light = str(self.ego.get_traffic_light().get_state()).split(".")[-1].lower()
        return {
            "offset_from_lane_center_m": round(-offset_right, 2),  # left-positive
            "lane_width_m": round(wp.lane_width, 2),
            "road_heading_minus_car_heading_deg": round(-_yaw_diff_deg(lane_yaw, yaw), 1),  # left-positive
            "road_turns_next_20m_deg": round(-bend, 1),
            "traffic_light": light,
            "speed_limit_mps": round(self.ego.get_speed_limit() / 3.6, 1),
            "route_hint": self.route_hint(),
            "objects": objs[:8],
        }

    def observe(self, track):
        self._drain()
        summary = self.base_summary()
        summary["route_hint"] = self.route_hint()
        summary["destination_in_m"] = int(len(self.route_np) - 1 - self.best_i)  # sat-nav style, always shown
        if self.control == "assist":
            summary.pop("steering_percent", None)
            summary["maneuver"] = self.maneuver
            summary["next_junction_choice"] = self.pending_turn
            summary.update(self.lanes())
        if track == "text":
            summary["scene"] = self.scene()
            return summary, None
        if self._front_img is None:
            self.world.tick()
            self._front_img = self._front_q.get(timeout=5.0)
        summary["cameras"] = ["front"]
        summary["image_age_s"] = round(self.now() - (self._front_img.timestamp - self.t0), 2)
        return summary, jpeg(_rgb(self._front_img), width=768)

    def render(self):
        if self._chase_img is None:
            return None
        return _rgb(self._chase_img)
