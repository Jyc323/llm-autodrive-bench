"""MCP server `autodrive_sandbox`: the same three tools for chat apps (Claude Code, Codex, Cursor).

The simulator runs in real time in a background thread (motion continues while the model thinks),
like DrivingBench's car. Use this to drive with a chat app, for example to compare a vendor app
against our plain runner.

    python -m autodrive.mcp_server --scenario S1 --seed 0 [--sim fake]

Register in Claude Code:  claude mcp add autodrive -- python -m autodrive.mcp_server --scenario S1
"""

import argparse
import base64
import json
import threading
import time

from mcp.server.fastmcp import FastMCP
from mcp.types import ImageContent, TextContent

from .contract import SERVER_NAME, instructions, validate_motion


class RealtimeLoop:
    def __init__(self, sim, track: str):
        self.sim, self.track = sim, track
        self.lock = threading.Lock()
        self.running = True
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        dt = self.sim.dt
        nxt = time.monotonic()
        while self.running:
            with self.lock:
                if not self.sim.done():
                    self.sim.tick()
            nxt += dt
            time.sleep(max(0.0, nxt - time.monotonic()))


def build(sim, track: str, seed: int) -> FastMCP:
    sim.reset(seed)
    loop = RealtimeLoop(sim, track)
    server = FastMCP(SERVER_NAME, instructions=instructions(sim.limits, track, sim.control) + f" Objective: {sim.objective}")

    def text(obj):
        return TextContent(type="text", text=json.dumps(obj, separators=(",", ":")))

    @server.tool()
    def observe() -> list:
        """See the road, actual speed/steering, and command state. Motion continues as you think."""
        if not loop.thread.is_alive():
            loop.thread.start()
        with loop.lock:
            summary, jpg = sim.observe(track)
            summary["episode"] = sim.outcome().to_dict() if sim.done() else None
        out = [text(summary)]
        if jpg:
            out.append(ImageContent(type="image", data=base64.b64encode(jpg).decode(), mimeType="image/jpeg"))
        return out

    @server.tool()
    def set_motion(direction: str, steering_percent: float, speed_mps: float, duration_s: float, reason: str = "") -> list:
        """Replace motion now. Percent is 0-100 of the maximum wheel angle; zero is straight. Duration is the
        lifetime, not a minimum replacement interval. Expiry starts braking.
        reason: optional short note on what this command is for; recorded, never executed."""
        motion, err = validate_motion(dict(direction=direction, steering_percent=steering_percent, speed_mps=speed_mps,
                                           duration_s=duration_s, reason=reason), sim.limits)
        if err:
            return [text({"status": "rejected", "error": err})]
        if not loop.thread.is_alive():
            loop.thread.start()
        with loop.lock:
            return [text(sim.set_motion(motion))]

    @server.tool()
    def stop_now(reason: str = "") -> list:
        """Cancel motion and begin braking. Observe to confirm standstill.
        reason: optional short note on why you are stopping; recorded, never executed."""
        with loop.lock:
            return [text(sim.stop(reason))]

    return server


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--scenario", default="S1")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--track", default="vision", choices=["vision", "text"])
    ap.add_argument("--sim", default="carla", choices=["carla", "fake"])
    ap.add_argument("--host", default="localhost")
    ap.add_argument("--port", type=int, default=2000)
    a = ap.parse_args()
    from .__main__ import make_sim

    sim = make_sim(a.sim, a.scenario, a.host, a.port)
    sim.control = "manual"  # the MCP server exposes DrivingBench's manual steering tools
    build(sim, a.track, a.seed).run()


if __name__ == "__main__":
    main()
