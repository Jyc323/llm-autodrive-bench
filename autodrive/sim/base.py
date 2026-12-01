"""What every simulator backend provides, and the command logic they share.

The command semantics follow DrivingBench: a motion runs for its lifetime and then the car brakes;
a new command replaces the old one at once; stop_now brakes.
"""

import io
from dataclasses import dataclass, field

from ..contract import Limits, Motion

STEER_RATE_PER_S = 1.5  # steering fraction per second (buildup, like a real wheel)


@dataclass
class CommandState:
    motion: Motion | None = None
    started_at: float = 0.0
    stopping: bool = False
    last_reason: str = ""

    def remaining(self, now: float) -> float:
        if not self.motion or self.stopping:
            return 0.0
        return max(0.0, self.motion.duration_s - (now - self.started_at))

    def targets(self, now: float) -> tuple[float, float]:
        """(target speed m/s, target steer left-positive fraction) at sim time `now`."""
        if not self.motion or self.stopping or self.remaining(now) <= 0:
            steer = self.motion.steer_signed if self.motion else 0.0
            return 0.0, steer
        return self.motion.speed_mps, self.motion.steer_signed

    def state_name(self, now: float, speed: float) -> str:
        if self.motion and not self.stopping and self.remaining(now) > 0:
            return "moving"
        return "braking" if speed > 0.05 else "stopped"


@dataclass
class Outcome:
    finished: bool = False
    progress: float = 0.0  # 0..1 along the route
    collisions: list = field(default_factory=list)  # [{t, other, impulse}]
    lane_invasions: int = 0
    red_lights: int = 0
    off_route_s: float = 0.0
    sim_time_s: float = 0.0
    end_reason: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "finished": self.finished,
            "progress": round(self.progress, 4),
            "collisions": self.collisions,
            "lane_invasions": self.lane_invasions,
            "red_lights": self.red_lights,
            "off_route_s": round(self.off_route_s, 2),
            "sim_time_s": round(self.sim_time_s, 2),
            "end_reason": self.end_reason,
            **self.extra,
        }


class Sim:
    """Backend interface. Times are simulator seconds."""

    limits: Limits
    objective: str = ""
    dt: float = 0.05
    control: str = "manual"  # manual: DrivingBench steering | assist: lane-keeping, the model picks maneuvers

    def reset(self, seed: int) -> None: ...

    def now(self) -> float: ...

    def speed(self) -> float: ...

    def steering_fraction(self) -> float:
        """Measured steering, left-positive fraction."""
        ...

    def set_motion(self, motion: Motion) -> dict:
        self.cmd.motion, self.cmd.started_at, self.cmd.stopping = motion, self.now(), False
        self.cmd.last_reason = motion.reason
        return {"status": "accepted"}

    def stop(self, reason: str = "") -> dict:
        self.cmd.stopping, self.cmd.last_reason = True, reason
        return {"status": "accepted"}

    def advance(self, seconds: float) -> None:
        """Run the world for `seconds` (whole ticks), stopping early when the episode is over."""
        ticks = max(0, round(seconds / self.dt))
        for _ in range(ticks):
            if self.done():
                return
            self.tick()

    def coast(self, seconds: float) -> None:
        """Run the world on (car braking) after the episode ended, for the video only."""
        self.cmd.stopping = True
        for _ in range(max(0, round(seconds / self.dt))):
            self.tick()

    def tick(self) -> None: ...

    def observe(self, track: str) -> tuple[dict, bytes | None]:
        """(summary dict, JPEG bytes or None). Text track: summary carries `scene`."""
        ...

    def done(self) -> bool: ...

    def outcome(self) -> Outcome: ...

    def close(self) -> None: ...

    # helpers
    def base_summary(self) -> dict:
        now = self.now()
        speed = self.speed()
        return {
            "sim_time_s": round(now, 2),
            "state": self.cmd.state_name(now, speed),
            "speed_mps": round(speed, 2),
            "steering_percent": round(self.steering_fraction() * 100, 1),
            "remaining_s": round(self.cmd.remaining(now), 2),
            "reason": self.cmd.last_reason,
        }


def jpeg(rgb_array, width: int = 768, quality: int = 80) -> bytes:
    from PIL import Image

    img = Image.fromarray(rgb_array)
    if img.width != width:
        img = img.resize((width, round(img.height * width / img.width)), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality)
    return buf.getvalue()
