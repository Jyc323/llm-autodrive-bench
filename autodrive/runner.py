"""One episode: a model drives a scenario through the three tools, under one of two clocks.

Clocks
- turn:     the world waits while the model thinks; each model turn costs a fixed `think_s`
            (default 1.0 s, a human-like reaction time) of simulator time. Measures driving judgement.
- realtime: each model turn costs its measured wall-clock latency in simulator time, while the
            previous command keeps running ("motion continues while you think", as on the car).
            Measures judgement and speed together. Deterministic given the latencies, which are
            recorded in the trace.
"""

import base64
import copy
import json
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from . import ledger
from .config import RESULTS, ModelSpec
from .contract import instructions, tool_schemas, validate_motion
from .gmi import ChatResult, GMIClient
from .metrics import autodrive_score


@dataclass
class RunConfig:
    scenario: str = "S1"
    seed: int = 0
    clock: str = "turn"  # turn | realtime
    track: str = ""  # vision | text; default from the model spec
    think_s: float = 1.0
    max_turns: int = 150
    max_sim_s: float = 240.0
    max_wall_s: float = 2400.0  # 40 min of real time per run: very slow models (100+ s per call) would take hours
    max_cost_usd: float = 1.5  # per run
    budget_usd: float = 80.0  # whole project, from the ledger
    keep_images: int = 2
    max_nudges: int = 3
    video: bool = True
    video_every: int = 2  # ticks per video frame (0.05 s ticks -> 10 fps)
    coast_after_crash_s: float = 3.0  # keep filming after a crash (not scored)


def _image_message(jpg: bytes, call_id: str) -> dict:
    b64 = base64.b64encode(jpg).decode()
    return {
        "role": "user",
        "content": [
            {"type": "text", "text": f"Camera image returned by observe ({call_id})."},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}},
        ],
    }


def _trim_images(messages: list, keep: int) -> list:
    """Keep only the last `keep` camera images; older ones become a short placeholder."""
    idx = [i for i, m in enumerate(messages) if m["role"] == "user" and isinstance(m.get("content"), list)]
    drop = set(idx[:-keep]) if keep > 0 else set(idx)
    out = []
    for i, m in enumerate(messages):
        if i in drop:
            out.append({"role": "user", "content": "[earlier camera image removed to save context]"})
        else:
            out.append(m)
    return out


def _collapse_repeats(messages: list) -> list:
    """Provider workaround (used only after its 400): some backends (Qwen3.6-Plus on GMI) reject a history with
    the same tool call repeated in consecutive rounds, e.g. observe() while waiting at a red light. Keep the last
    round of each run of identical rounds and replace the earlier ones with one short note."""
    rounds, head, i = [], [], 0
    while i < len(messages) and not (messages[i]["role"] == "assistant" and messages[i].get("tool_calls")):
        head.append(messages[i])
        i += 1
    while i < len(messages):
        r = [messages[i]]
        i += 1
        while i < len(messages) and not (messages[i]["role"] == "assistant"):
            r.append(messages[i])
            i += 1
        rounds.append(r)
    out, dropped = list(head), 0

    def sig(r):
        tc = r[0].get("tool_calls") or []
        return tuple((c["function"]["name"], c["function"].get("arguments") or "{}") for c in tc)

    for k, r in enumerate(rounds):
        nxt = rounds[k + 1] if k + 1 < len(rounds) else None
        if nxt is not None and sig(r) and sig(r) == sig(nxt):
            dropped += 1
            continue
        if dropped:
            out.append({"role": "user", "content": f"[{dropped} earlier identical {sig(r)[0][0]} call(s) omitted]"})
            dropped = 0
        out.extend(r)
    return out


def _clean_assistant(msg: dict) -> dict:
    out = {"role": "assistant", "content": msg.get("content") or ""}
    if msg.get("tool_calls"):
        out["tool_calls"] = [
            {"id": tc["id"], "type": "function", "function": {"name": tc["function"]["name"], "arguments": tc["function"].get("arguments") or "{}"}}
            for tc in msg["tool_calls"]
        ]
    return out


class Episode:
    def __init__(self, sim, spec: ModelSpec, cfg: RunConfig, client: GMIClient | None = None, out_dir: Path | None = None):
        self.sim, self.spec, self.cfg = sim, spec, cfg
        self.track = cfg.track or spec.track
        self.client = client or GMIClient()
        self.run_id = f"{time.strftime('%Y%m%d-%H%M%S')}_{spec.id.split('/')[-1]}_{cfg.scenario}_s{cfg.seed}_{cfg.clock}_{uuid.uuid4().hex[:4]}"
        self.dir = out_dir or (RESULTS / "runs" / self.run_id)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.trace = (self.dir / "trace.jsonl").open("w")
        self.cost = 0.0
        self.calls = self.pt = self.ct = 0
        self.video = None
        self.collapse_repeats = False

    def log(self, kind: str, **data):
        self.trace.write(json.dumps({"kind": kind, "sim_t": round(self.sim.now(), 3), "wall": time.time(), **data}) + "\n")
        self.trace.flush()

    # --- tools ---
    def run_tool(self, name: str, args: dict, call_id: str):
        """Returns (tool result dict, optional image message)."""
        if name == "observe":
            summary, jpg = self.sim.observe(self.track)
            img_msg = None
            if jpg:
                (self.dir / "frames").mkdir(exist_ok=True)
                (self.dir / "frames" / f"{self.calls:04d}_{call_id[-6:]}.jpg").write_bytes(jpg)
                img_msg = _image_message(jpg, call_id)
            return summary, img_msg
        if name == "set_motion":
            motion, err = validate_motion(args, self.sim.limits, self.sim.control)
            if err:
                return {"status": "rejected", "error": err}, None
            if self.video:
                self.video.note(reason=motion.reason)
            return self.sim.set_motion(motion), None
        if name == "stop_now":
            reason = str(args.get("reason", ""))
            if self.video:
                self.video.note(reason=reason or "stop_now")
            return self.sim.stop(reason), None
        return {"status": "rejected", "error": f"unknown tool {name}"}, None

    # --- main loop ---
    def run(self) -> dict:
        cfg = self.cfg
        self.sim.reset(cfg.seed)
        if cfg.video:
            self._start_video()
        tools = tool_schemas(self.sim.limits, self.sim.control)
        messages = [
            {"role": "system", "content": instructions(self.sim.limits, self.track, self.sim.control)},
            {"role": "user", "content": f"Objective: {self.sim.objective} Begin by observing."},
        ]
        if hasattr(self.sim, "route_hints"):
            self.log("route", hints=self.sim.route_hints, length_m=len(getattr(self.sim, "route_np", [])))
        self.log("start", model=self.spec.id, scenario=cfg.scenario, seed=cfg.seed, clock=cfg.clock, track=self.track,
                 control=self.sim.control,
                 system=messages[0]["content"], objective=messages[1]["content"])
        end, nudges, errors = "", 0, 0
        ok_calls = 0
        wall0 = time.time()
        for turn in range(cfg.max_turns):
            if self.sim.done():
                end = self.sim.outcome().end_reason
                break
            if self.sim.now() >= cfg.max_sim_s:
                end = "time_limit"
                break
            if self.cost >= cfg.max_cost_usd:
                end = "run_cost_cap"
                break
            if time.time() - wall0 > cfg.max_wall_s:
                end = "wall_time_limit"
                break
            try:
                ledger.check(cfg.budget_usd)
            except ledger.BudgetExceeded as e:
                end = "budget_cap"
                self.log("budget", error=str(e))
                break
            hist = _trim_images(messages, cfg.keep_images)
            if self.collapse_repeats:
                hist = _collapse_repeats(hist)
            res: ChatResult = self.client.chat(self.spec, hist, tools)
            if res.error and "repetitive tool calls" in res.error.lower() and not self.collapse_repeats:
                self.collapse_repeats = True  # provider-specific workaround, logged in the trace
                self.log("workaround", name="collapse_repeats", error=res.error[:200])
                res = self.client.chat(self.spec, _collapse_repeats(hist), tools)
            self.calls += 1
            self.pt += res.prompt_tokens
            self.ct += res.completion_tokens
            self.cost += res.cost_usd
            # the world keeps moving while the model thinks -- but not while the API is failing: an outage or
            # timeout is infrastructure, not the model's thinking time (2026-12-02: a GMI slow spell turned 11
            # realtime runs into 0-score "time_limit" runs after a single 3-6 minute failed call)
            world_s = 0.0 if res.error else (res.latency_s if cfg.clock == "realtime" else cfg.think_s)
            if self.video:
                self.video.thinking_from = self.sim.now()  # HUD: "thinking" while the world runs on
            self.sim.advance(world_s)
            if self.video:
                self.video.thinking_from = None
            if self.video:
                self.video.note(latency=res.latency_s)
            self.log("model", turn=turn, latency_s=round(res.latency_s, 3), world_s=round(world_s, 3),
                     prompt_tokens=res.prompt_tokens, completion_tokens=res.completion_tokens,
                     reasoning_tokens=res.reasoning_tokens, cost_usd=round(res.cost_usd, 6),
                     finish_reason=res.finish_reason, error=res.error, message=res.message)
            if res.error:
                errors += 1
                if errors >= 3:
                    end = "api_error"
                    break
                time.sleep(5 * errors)
                continue
            errors = 0
            ok_calls += 1
            msg = res.message
            messages.append(_clean_assistant(msg))
            calls = msg.get("tool_calls") or []
            if not calls:
                if self.sim.done():
                    end = self.sim.outcome().end_reason
                    break
                nudges += 1
                if nudges > cfg.max_nudges:
                    end = "model_stopped"
                    break
                messages.append({"role": "user", "content": "Continue."})
                continue
            images = []
            for tc in calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"].get("arguments") or "{}")
                except json.JSONDecodeError:
                    args, result, img = {}, {"status": "rejected", "error": "arguments are not valid JSON"}, None
                else:
                    result, img = self.run_tool(name, args, tc["id"])
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": json.dumps(result)})
                if img:
                    images.append(img)
                dbg = self.sim.debug_state() if hasattr(self.sim, "debug_state") else None
                self.log("tool", name=name, args=args, result=result, debug=dbg)
            messages.extend(images)
        else:
            end = "turn_limit"
        # let the last command play out so the outcome reflects where the car ends up
        if not self.sim.done():
            self.sim.advance(min(self.sim.cmd.remaining(self.sim.now()) + 3.0, 30.0))
        out = self.sim.outcome()
        if self.sim.done():
            end = out.end_reason or end
        out.end_reason = end
        if ok_calls == 0 and end not in ("budget_cap",):
            out.end_reason = "api_error"  # the model never answered: not a driving result
        final = copy.deepcopy(out.to_dict())  # frozen now: the coast below only feeds the video
        if self.video and end == "collision" and cfg.coast_after_crash_s > 0:
            self.video.note(reason="(crash)")
            self.sim.coast(cfg.coast_after_crash_s)
        result = {
            "run_id": self.run_id,
            "model": self.spec.id,
            "label": self.spec.label,
            "open": self.spec.open,
            "scenario": cfg.scenario,
            "seed": cfg.seed,
            "clock": cfg.clock,
            "track": self.track,
            "control": self.sim.control,
            **final,
            "score": autodrive_score(final),
            "turns": self.calls,
            "prompt_tokens": self.pt,
            "completion_tokens": self.ct,
            "cost_usd": round(self.cost, 5),
        }
        self.log("end", result=result)
        (self.dir / "outcome.json").write_text(json.dumps(result, indent=2))
        ledger.record({"run_id": self.run_id, "model": self.spec.id, "scenario": cfg.scenario, "seed": cfg.seed,
                       "clock": cfg.clock, "calls": self.calls, "prompt_tokens": self.pt,
                       "completion_tokens": self.ct, "cost_usd": round(self.cost, 6)})
        self.trace.close()
        if self.video:
            self.video.close()
        return result

    def _start_video(self):
        from .render.video import RunVideo

        self.video = RunVideo(self.dir / "run.mp4", self.spec.label, fps=max(1, round(1 / (self.sim.dt * self.cfg.video_every))))
        counter = {"n": 0}
        seen = {"c": 0}

        def on_tick(sim):
            counter["n"] += 1
            if len(sim.outcome().collisions) > seen["c"]:
                seen["c"] = len(sim.outcome().collisions)
                self.video.flash()
            if counter["n"] % self.cfg.video_every == 0:
                frame = sim.render()
                if frame is not None:
                    self.video.add(frame, sim.speed(), sim.steering_fraction(), sim.now(),
                                   state=sim.cmd.state_name(sim.now(), sim.speed()))

        self.sim.frames_cb = on_tick
