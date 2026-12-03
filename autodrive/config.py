"""Paths, the GMI key, and the model list."""

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / "results"
CONFIGS = ROOT / "configs"
GMI_BASE_URL = os.getenv("GMI_BASE_URL", "https://api.gmi-serving.com/v1")


def load_env():
    """Read KEY=VALUE lines from .env files (repo, then its parent) without overriding the shell."""
    for path in (ROOT / ".env", ROOT.parent / ".env"):
        if not path.exists():
            continue
        for line in path.read_text().splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip().strip("'\""))


def gmi_key() -> str:
    load_env()
    key = os.getenv("GMI_API_KEY", "")
    if not key:
        raise SystemExit("GMI_API_KEY is not set (put it in .env or export it).")
    return key


@dataclass
class ModelSpec:
    id: str
    label: str
    org: str = ""
    open: bool | str = False  # True, False or "partial"
    role: str = "main"
    track: str = "vision"
    price_in: float = 0.0  # $ per 1M input tokens
    price_out: float = 0.0
    extra: dict = field(default_factory=dict)

    def cost(self, prompt_tokens: int, completion_tokens: int) -> float:
        return (prompt_tokens * self.price_in + completion_tokens * self.price_out) / 1e6


def load_models(path: Path | None = None) -> dict[str, ModelSpec]:
    data = yaml.safe_load((path or CONFIGS / "models.yaml").read_text())
    defaults = data.get("defaults", {})
    out = {}
    for m in data["models"]:
        price = m.get("price", {})
        extra = {**defaults, **m.get("extra", {})}
        out[m["id"]] = ModelSpec(
            id=m["id"],
            label=m.get("label", m["id"]),
            org=m.get("org", ""),
            open=m.get("open", False) if m.get("open") == "partial" else bool(m.get("open", False)),
            role=m.get("role", "main"),
            track=m.get("track", "vision"),
            price_in=float(price.get("in", 0)),
            price_out=float(price.get("out", 0)),
            extra=extra,
        )
    return out


def get_model(model_id: str) -> ModelSpec:
    models = load_models()
    if model_id in models:
        return models[model_id]
    for spec in models.values():  # allow the label or a unique suffix
        if model_id in (spec.label, spec.id.split("/")[-1]):
            return spec
    return ModelSpec(id=model_id, label=model_id, extra={"temperature": 0.2, "max_tokens": 1500})
