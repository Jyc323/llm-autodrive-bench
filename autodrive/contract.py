"""The three tools, kept as close as possible to DrivingBench's `drivingbench_sandbox`.

Names, argument names, meanings and wording follow drivingbench_harness_v1 (MIT,
shared/contracts.py and mcp/tools.py, v1.2). Differences, all documented in docs/method.md:
- speed range depends on the scenario: 0.5-3.5 m/s on the cone course (theirs), 0.5-14 m/s on roads;
- observe on the text track returns a structured scene description instead of camera images;
- observe adds `route_hint` (a sat-nav style instruction) on road scenarios.
"""

from dataclasses import dataclass

SERVER_NAME = "autodrive_sandbox"
DURATION_RANGE_S = (5.0, 60.0)
REASON_MAX_CHARS = 600


@dataclass(frozen=True)
class Limits:
    speed_min: float = 0.5
    speed_max: float = 3.5
    typical_speed: float = 1.0
    duration_min: float = DURATION_RANGE_S[0]
    duration_max: float = DURATION_RANGE_S[1]


CONE_LIMITS = Limits()
ROAD_LIMITS = Limits(speed_max=14.0, typical_speed=8.0)


def instructions(limits: Limits, track: str) -> str:
    see = (
        "Observe the road (camera images)"
        if track == "vision"
        else "Observe the road (a structured text description of the scene; there is no camera image)"
    )
    return (
        f"You are driving a car in a driving simulator through the {SERVER_NAME} tools. {see}, then use "
        "set_motion(direction, steering_percent, speed_mps, duration_s, reason). "
        f"Speed is {limits.speed_min}-{limits.speed_max} m/s (typically {limits.typical_speed}). "
        f"Duration is {limits.duration_min:g}-{limits.duration_max:g} s: the command's lifetime, "
        "not a minimum interval before its replacement. "
        "Direction is left, right or straight. Percent is 0-100 of the maximum wheel angle; zero means straight. "
        "reason is an optional brief annotation, recorded for the operator; it never affects the car. "
        "Commands replace globally and start on acceptance. Motion continues while you think; "
        "expiry starts braking. "
        "Observe measured steering_percent (same scale, positive left) and movement. "
        "Use stop_now then observe to confirm standstill. "
        "A rejected command leaves the previous one unchanged; after an uncertain result, observe rather than blindly retrying. "
        "sim_time_s is the simulator clock; compare it across calls to learn your own latency."
    )


def tool_schemas(limits: Limits) -> list[dict]:
    """OpenAI function-calling definitions."""
    # no maxLength: some backends (Gemma on GMI) reject it; the runner truncates reason instead
    reason = {"type": "string", "description": f"at most {REASON_MAX_CHARS} characters"}
    return [
        {
            "type": "function",
            "function": {
                "name": "observe",
                "description": "See the road, actual speed/steering, and command state. Motion continues as you think.",
                "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "set_motion",
                "description": (
                    "Replace motion now. Percent is 0-100 of the maximum wheel angle; zero is straight. "
                    f"Speed {limits.speed_min}-{limits.speed_max} m/s, typically {limits.typical_speed}. "
                    f"Duration {limits.duration_min:g}-{limits.duration_max:g} s. "
                    "Duration is the lifetime, not a minimum replacement interval. It includes steering buildup "
                    "and launch delay. Expiry starts braking, not guaranteed standstill. "
                    "reason: optional short note on what this command is for; recorded, never executed."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "direction": {"type": "string", "enum": ["left", "right", "straight"]},
                        "steering_percent": {"type": "number", "minimum": 0, "maximum": 100},
                        "speed_mps": {"type": "number", "minimum": limits.speed_min, "maximum": limits.speed_max},
                        "duration_s": {"type": "number", "minimum": limits.duration_min, "maximum": limits.duration_max},
                        "reason": reason,
                    },
                    "required": ["direction", "steering_percent", "speed_mps", "duration_s"],
                    "additionalProperties": False,
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "stop_now",
                "description": (
                    "Cancel motion and begin braking. Observe to confirm standstill. "
                    "reason: optional short note on why you are stopping; recorded, never executed."
                ),
                "parameters": {"type": "object", "properties": {"reason": reason}, "additionalProperties": False},
            },
        },
    ]


@dataclass
class Motion:
    direction: str
    steering_percent: float
    speed_mps: float
    duration_s: float
    reason: str = ""

    @property
    def steer_signed(self) -> float:
        """Left-positive fraction in [-1, 1] (DrivingBench convention)."""
        sign = {"left": 1.0, "right": -1.0, "straight": 0.0}[self.direction]
        return sign * self.steering_percent / 100.0


def validate_motion(args: dict, limits: Limits) -> tuple[Motion | None, str]:
    allowed = {"direction", "steering_percent", "speed_mps", "duration_s", "reason"}
    extra = set(args) - allowed
    if extra:
        return None, f"unexpected arguments: {sorted(extra)}"
    try:
        m = Motion(
            direction=str(args["direction"]),
            steering_percent=float(args["steering_percent"]),
            speed_mps=float(args["speed_mps"]),
            duration_s=float(args["duration_s"]),
            reason=str(args.get("reason", ""))[:REASON_MAX_CHARS],
        )
    except (KeyError, TypeError, ValueError) as e:
        return None, f"invalid arguments: {e}"
    if m.direction not in ("left", "right", "straight"):
        return None, "direction must be left, right or straight"
    if not 0 <= m.steering_percent <= 100:
        return None, "steering_percent must be 0-100"
    if not limits.speed_min <= m.speed_mps <= limits.speed_max:
        return None, f"speed_mps must be {limits.speed_min}-{limits.speed_max}"
    if not limits.duration_min <= m.duration_s <= limits.duration_max:
        return None, f"duration_s must be {limits.duration_min:g}-{limits.duration_max:g}"
    return m, ""
