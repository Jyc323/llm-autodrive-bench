"""Full loop on the fake simulator with a scripted 'model' (no API calls)."""

import json

from autodrive.config import ModelSpec
from autodrive.gmi import ChatResult
from autodrive.runner import Episode, RunConfig
from autodrive.sim.fake import FakeSim


class ScriptedClient:
    """Observe, then steer by the text-track scene; brakes for pedestrians."""

    def __init__(self):
        self.n = 0

    def chat(self, spec, messages, tools=None, retries=1):
        self.n += 1
        assist = bool(tools) and "maneuver" in tools[1]["function"]["parameters"]["properties"]
        last_tool = next((m for m in reversed(messages) if m["role"] == "tool"), None)
        if self.n % 2 == 1 or last_tool is None:
            calls = [{"id": f"c{self.n}", "type": "function", "function": {"name": "observe", "arguments": "{}"}}]
        else:
            obs = json.loads(last_tool["content"])
            scene = obs.get("scene", {})
            off = scene.get("offset_from_lane_center_m", 0.0)
            hint = scene.get("route_hint", "")
            ped = any(o["type"] == "pedestrian" and o["ahead_m"] < 25 and abs(o["left_m"]) < 6 for o in scene.get("objects", []))
            if "destination" in hint or ped:
                calls = [{"id": f"c{self.n}", "type": "function", "function": {"name": "stop_now", "arguments": json.dumps({"reason": hint})}}]
            elif assist:
                args = {"maneuver": "follow_lane", "speed_mps": 6.0, "duration_s": 5, "reason": hint}
                calls = [{"id": f"c{self.n}", "type": "function", "function": {"name": "set_motion", "arguments": json.dumps(args)}}]
            else:
                s = max(-1, min(1, -off * 0.08 + scene.get("road_heading_minus_car_heading_deg", 0) * 0.02
                                + scene.get("road_turns_next_20m_deg", 0) * 0.004))
                args = {"direction": "left" if s > 0.02 else ("right" if s < -0.02 else "straight"),
                        "steering_percent": round(min(100, abs(s) * 100), 1), "speed_mps": 6.0, "duration_s": 5, "reason": hint}
                calls = [{"id": f"c{self.n}", "type": "function", "function": {"name": "set_motion", "arguments": json.dumps(args)}}]
        return ChatResult(message={"role": "assistant", "content": "", "tool_calls": calls}, latency_s=0.8,
                          prompt_tokens=1000, completion_tokens=50, cost_usd=0.001)


def run(tmp_path, scenario, clock, track="text"):
    spec = ModelSpec(id="test/scripted", label="Scripted", track=track)
    cfg = RunConfig(scenario=scenario, seed=1, clock=clock, max_turns=200, video=True, budget_usd=1e9)
    ep = Episode(FakeSim(scenario), spec, cfg, client=ScriptedClient(), out_dir=tmp_path)
    import autodrive.ledger as L
    L.LEDGER = tmp_path / "ledger.csv"
    return ep.run()


def test_turn_based_drives(tmp_path):
    r = run(tmp_path, "S1", "turn")
    assert r["progress"] > 0.3, r
    assert (tmp_path / "run.mp4").stat().st_size > 1000
    assert r["turns"] > 5


def test_realtime_and_pedestrian(tmp_path):
    r = run(tmp_path, "S2", "realtime")
    assert r["end_reason"], r
    assert "score" in r


def test_manual_control_scenario(tmp_path):
    r = run(tmp_path, "S1M", "turn")
    assert r["control"] == "manual" and r["turns"] > 5, r


def test_assist_keeps_lane(tmp_path):
    r = run(tmp_path, "S1", "turn")
    assert r["control"] == "assist" and r["progress"] > 0.5 and r["lane_invasions"] == 0, r


def test_vision_track_sends_images(tmp_path):
    run(tmp_path, "S1", "turn", track="vision")
    assert list((tmp_path / "frames").glob("*.jpg"))
