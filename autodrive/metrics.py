"""AutoDrive Score: route progress times infraction penalties (CARLA Leaderboard style).

Penalty factors follow the CARLA Leaderboard driving score: pedestrian 0.50, vehicle 0.60,
static object 0.65, red light 0.70. Lane invasions are our addition (0.95 each).
"""

PENALTY = {"pedestrian": 0.50, "vehicle": 0.60, "static": 0.65, "roadside": 0.65}
RED_LIGHT = 0.70
LANE_INVASION = 0.95


def collision_kind(other: str) -> str:
    o = (other or "").lower()
    if "walker" in o or "pedestrian" in o:
        return "pedestrian"
    if "vehicle" in o:
        return "vehicle"
    return "static"


def autodrive_score(outcome: dict) -> float:
    factor = 1.0
    for c in outcome.get("collisions", []):
        factor *= PENALTY.get(collision_kind(c.get("other", "")), 0.65)
    factor *= RED_LIGHT ** int(outcome.get("red_lights", 0))
    factor *= LANE_INVASION ** min(int(outcome.get("lane_invasions", 0)), 10)
    return round(100.0 * float(outcome.get("progress", 0.0)) * factor, 2)
