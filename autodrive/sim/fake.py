"""A tiny 2D simulator for rehearsals and tests: no CARLA, no GPU.

A kinematic bicycle on a curved road, with an optional pedestrian that steps out. It renders a
simple heading-up top-down view, so the whole pipeline (tools, clocks, traces, video) can be
checked on a laptop before CARLA is ready. Its numbers mean nothing for the benchmark.
"""

import math
import random

import numpy as np
from PIL import Image, ImageDraw

from ..contract import ROAD_LIMITS, Limits
from .base import STEER_RATE_PER_S, CommandState, Outcome, Sim, jpeg

WHEELBASE = 2.8
MAX_WHEEL_RAD = math.radians(35)
ROAD_HALF_WIDTH = 3.5


def make_route(seed: int) -> np.ndarray:
    rng = random.Random(seed)
    pts, x, y, h = [], 0.0, 0.0, 0.0
    segments = [(60, 0.0), (40, rng.choice([-1, 1]) * 0.02), (50, 0.0), (40, rng.choice([-1, 1]) * 0.025), (60, 0.0)]
    for length, curv in segments:
        for _ in range(int(length)):
            pts.append((x, y))
            h += curv
            x += math.cos(h)
            y += math.sin(h)
    pts.append((x, y))
    return np.array(pts)


class FakeSim(Sim):
    def __init__(self, scenario: str = "S1", limits: Limits = ROAD_LIMITS, dt: float = 0.05, pedestrian: bool | None = None):
        self.control = "manual" if scenario.endswith("M") else "assist"
        scenario = scenario.rstrip("M")
        self.limits, self.dt, self.scenario = limits, dt, scenario
        self.pedestrian_enabled = scenario == "S2" if pedestrian is None else pedestrian
        self.objective = (
            "Drive along the road to the end of the route and stop there. Stay on the road. "
            "Watch for pedestrians."
        )
        self.frames_cb = None
        self.reset(0)

    def reset(self, seed: int) -> None:
        self.route = make_route(seed)
        self.t = 0.0
        self.x, self.y = self.route[0]
        d = self.route[1] - self.route[0]
        self.h = math.atan2(d[1], d[0])
        self.v = 0.0
        self.steer = 0.0
        self.cmd = CommandState()
        self.out = Outcome()
        self.best_i = 0
        self.ped = None
        if self.pedestrian_enabled:
            i = 120
            p, q = self.route[i], self.route[i + 1]
            n = np.array([-(q - p)[1], (q - p)[0]])
            n = n / np.linalg.norm(n)
            self.ped = {"i": i, "pos": p + n * (ROAD_HALF_WIDTH + 2.0), "dir": -n, "moving": False, "speed": 1.4}
        self._last_lateral_out = False

    def now(self):
        return self.t

    def speed(self):
        return self.v

    def steering_fraction(self):
        return self.steer

    def _nearest(self):
        d = np.linalg.norm(self.route - np.array([self.x, self.y]), axis=1)
        lo, hi = max(0, self.best_i - 15), min(len(self.route), self.best_i + 30)
        i = lo + int(np.argmin(d[lo:hi]))
        j = min(i, len(self.route) - 2)
        a, b = self.route[j + 1] - self.route[j], np.array([self.x, self.y]) - self.route[j]
        lateral = abs(a[0] * b[1] - a[1] * b[0]) / (np.linalg.norm(a) + 1e-9)
        return i, float(lateral)

    def tick(self):
        dt = self.dt
        v_t, s_t = self.cmd.targets(self.t)
        if self.control == "assist":  # pure pursuit on the route, 8 m ahead
            j = min(self.best_i + 8, len(self.route) - 1)
            tx, ty = self.route[j]
            alpha = (math.atan2(ty - self.y, tx - self.x) - self.h + math.pi) % (2 * math.pi) - math.pi
            s_t = max(-1.0, min(1.0, math.atan2(2 * WHEELBASE * math.sin(alpha), 8.0) / MAX_WHEEL_RAD))
        ds = max(-STEER_RATE_PER_S * dt, min(STEER_RATE_PER_S * dt, s_t - self.steer))
        self.steer += ds
        accel = max(-4.0, min(2.0, (v_t - self.v) * 1.5))
        self.v = max(0.0, self.v + accel * dt)
        wheel = self.steer * MAX_WHEEL_RAD
        self.h += self.v / WHEELBASE * math.tan(wheel) * dt  # left-positive
        self.x += self.v * math.cos(self.h) * dt
        self.y += self.v * math.sin(self.h) * dt
        self.t += dt
        i, lat = self._nearest()
        self.best_i = max(self.best_i, i)
        self.out.progress = self.best_i / (len(self.route) - 1)
        off = lat > ROAD_HALF_WIDTH
        if off:
            self.out.off_route_s += dt
        if off and not self._last_lateral_out:
            self.out.lane_invasions += 1
        self._last_lateral_out = off
        if lat > ROAD_HALF_WIDTH + 4:
            self.out.collisions.append({"t": round(self.t, 2), "other": "roadside", "impulse": 1.0})
        if self.ped:
            p = self.ped
            if not p["moving"] and self.best_i >= p["i"] - 25:
                p["moving"] = True
            if p["moving"]:
                p["pos"] = p["pos"] + p["dir"] * p["speed"] * dt
            if np.linalg.norm(p["pos"] - np.array([self.x, self.y])) < 1.6 and self.v > 0.3:
                if not any(c["other"] == "pedestrian" for c in self.out.collisions):
                    self.out.collisions.append({"t": round(self.t, 2), "other": "pedestrian", "impulse": self.v})
        if self.out.progress > 0.97 and self.v < 0.1:
            self.out.finished = True
        self.out.sim_time_s = self.t
        if self.frames_cb:
            self.frames_cb(self)

    def done(self):
        if self.out.finished:
            self.out.end_reason = "finished"
        elif self.out.collisions:
            self.out.end_reason = "collision"
        return bool(self.out.finished or self.out.collisions)

    def outcome(self):
        return self.out

    def debug_state(self) -> dict:
        return {"route_idx": int(self.best_i), "route_len": len(self.route), "off_route_m": 0.0, "light": None, "pending_turn": None}

    def route_hint(self) -> str:
        i = self.best_i
        ahead = self.route[min(i + 40, len(self.route) - 1)] - np.array([self.x, self.y])
        ang = math.atan2(ahead[1], ahead[0]) - self.h
        ang = (ang + math.pi) % (2 * math.pi) - math.pi
        remaining = (len(self.route) - 1 - i)
        if remaining < 15:
            return f"destination in {remaining} m: stop there"
        if abs(ang) < 0.12:
            return "road continues straight"
        return f"road bends {'left' if ang > 0 else 'right'} ahead"

    def scene(self) -> dict:
        i, lat = self._nearest()
        p, q = self.route[i], self.route[min(i + 1, len(self.route) - 1)]
        a, b = q - p, np.array([self.x, self.y]) - p
        side = a[0] * b[1] - a[1] * b[0]
        road_h = math.atan2(*(q - p)[::-1])
        k = min(i + 20, len(self.route) - 2)
        r2 = self.route[k + 1] - self.route[k]
        head_err = (road_h - self.h + math.pi) % (2 * math.pi) - math.pi
        bend = (math.atan2(r2[1], r2[0]) - road_h + math.pi) % (2 * math.pi) - math.pi
        objs = []
        if self.ped:
            rel = self.ped["pos"] - np.array([self.x, self.y])
            fwd = rel[0] * math.cos(self.h) + rel[1] * math.sin(self.h)
            left = -rel[0] * math.sin(self.h) + rel[1] * math.cos(self.h)
            if 0 < fwd < 60:
                objs.append({"type": "pedestrian", "ahead_m": round(fwd, 1), "left_m": round(left, 1), "moving": self.ped["moving"]})
        return {
            "offset_from_lane_center_m": round(float(lat) * (1 if side > 0 else -1), 2),
            "lane_half_width_m": ROAD_HALF_WIDTH,
            "road_heading_minus_car_heading_deg": round(math.degrees(head_err), 1),
            "road_turns_next_20m_deg": round(math.degrees(bend), 1),
            "route_hint": self.route_hint(),
            "objects": objs,
        }

    def render(self, size=(768, 432), scale=6.0) -> np.ndarray:
        w, h = size
        img = Image.new("RGB", size, (70, 120, 60))
        dr = ImageDraw.Draw(img)
        c, s = math.cos(-self.h + math.pi / 2), math.sin(-self.h + math.pi / 2)

        def tf(px, py):
            dx, dy = px - self.x, py - self.y
            rx, ry = dx * c - dy * s, dx * s + dy * c
            return w / 2 + rx * scale, h * 0.8 - ry * scale

        pts = [tf(*p) for p in self.route]
        dr.line(pts, fill=(60, 60, 60), width=int(ROAD_HALF_WIDTH * 2 * scale))
        dr.line(pts, fill=(230, 230, 230), width=1)
        if self.ped:
            px, py = tf(*self.ped["pos"])
            dr.ellipse([px - 5, py - 5, px + 5, py + 5], fill=(240, 200, 0))
        cx, cy = w / 2, h * 0.8
        dr.rectangle([cx - 6, cy - 12, cx + 6, cy + 12], fill=(200, 30, 30))
        return np.array(img)

    def observe(self, track):
        summary = self.base_summary()
        if self.control == "assist":
            summary.pop("steering_percent", None)
            summary["maneuver"] = getattr(self.cmd.motion, "maneuver", "") if self.cmd.motion else "follow_lane"
        if track == "text":
            summary["scene"] = self.scene()
            return summary, None
        summary["route_hint"] = self.route_hint()
        summary["cameras"] = ["front"]
        return summary, jpeg(self.render())
