"""One OpenAI-compatible chat call to GMI, with latency, usage and cost."""

import time
from dataclasses import dataclass, field

from openai import APIStatusError, OpenAI

from .config import GMI_BASE_URL, ModelSpec, gmi_key


@dataclass
class ChatResult:
    message: dict  # assistant message as a plain dict (role, content, tool_calls)
    latency_s: float
    prompt_tokens: int = 0
    completion_tokens: int = 0
    reasoning_tokens: int = 0
    cost_usd: float = 0.0
    finish_reason: str = ""
    error: str = ""
    raw_usage: dict = field(default_factory=dict)


class GMIClient:
    def __init__(self, key: str | None = None, base_url: str = GMI_BASE_URL, timeout: float = 180):
        self.client = OpenAI(api_key=key or gmi_key(), base_url=base_url, timeout=timeout, max_retries=0)

    def chat(self, spec: ModelSpec, messages: list, tools: list | None = None, retries: int = 1) -> ChatResult:
        body = {"model": spec.id, "messages": messages}
        for k in ("temperature", "max_tokens", "top_p", "reasoning_effort"):
            if k in spec.extra and spec.extra[k] is not None:
                body[k] = spec.extra[k]
        if tools:
            body["tools"] = tools
            body["tool_choice"] = "auto"
        last_error = ""
        for attempt in range(retries + 1):
            t0 = time.monotonic()
            try:
                resp = self.client.chat.completions.create(**body)
            except APIStatusError as e:
                last_error = f"HTTP {e.status_code}: {str(e.message)[:300]}"
                # a model that rejects our temperature: retry once with temperature 1
                if "temperature" in last_error and body.get("temperature") != 1:
                    body["temperature"] = 1
                    continue
                if e.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(2 + 3 * attempt)
                    continue
                return ChatResult(message={}, latency_s=time.monotonic() - t0, error=last_error)
            except Exception as e:  # network, timeout
                last_error = f"{type(e).__name__}: {str(e)[:300]}"
                if attempt < retries:
                    time.sleep(2)
                    continue
                return ChatResult(message={}, latency_s=time.monotonic() - t0, error=last_error)
            latency = time.monotonic() - t0
            choice = resp.choices[0] if resp.choices else None
            msg = choice.message.model_dump(exclude_none=True) if choice else {}
            msg = {k: v for k, v in msg.items() if k in ("role", "content", "tool_calls", "reasoning_content")}
            msg.setdefault("role", "assistant")
            u = resp.usage.model_dump() if resp.usage else {}
            pt = int(u.get("prompt_tokens") or 0)
            ct = int(u.get("completion_tokens") or 0)
            rt = int(((u.get("completion_tokens_details") or {}).get("reasoning_tokens")) or 0)
            return ChatResult(
                message=msg,
                latency_s=latency,
                prompt_tokens=pt,
                completion_tokens=ct,
                reasoning_tokens=rt,
                cost_usd=spec.cost(pt, ct),
                finish_reason=(choice.finish_reason or "") if choice else "",
                raw_usage=u,
            )
        return ChatResult(message={}, latency_s=0.0, error=last_error)
