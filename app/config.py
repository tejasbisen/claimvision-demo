"""Runtime configuration. Everything is an environment variable, and no secret
has a default value: the app refuses to call a model without a key."""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # a missing python-dotenv must not stop tests or the eval CLI
    from dotenv import load_dotenv

    load_dotenv()
except Exception:  # pragma: no cover
    pass

ROOT = Path(__file__).resolve().parent.parent


def _float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _list(name: str, default: str) -> tuple:
    return tuple(x.strip() for x in os.getenv(name, default).split(",") if x.strip())


@dataclass(frozen=True)
class Settings:
    # Groq's OpenAI-compatible endpoint. Any compatible host works (self-hosted vLLM included).
    api_base: str = os.getenv("VISION_API_BASE", "https://api.groq.com/openai/v1")
    api_key: str = os.getenv("GROQ_API_KEY", os.getenv("VISION_API_KEY", ""))

    # The only approved model that can see images. It reads every photo.
    vision_model: str = os.getenv("VISION_MODEL", os.getenv("GROQ_VISION_MODEL", "qwen/qwen3.8-27b"))
    # "none" = instruct mode: fastest, cheapest, least likely to run out of output tokens.
    # Try "low" if damage calls look weak in rehearsal.
    reasoning_effort: str = os.getenv("VISION_REASONING_EFFORT", "none")
    reasoning_format: str = os.getenv("VISION_REASONING_FORMAT", "hidden")
    temperature: float = _float("VISION_TEMPERATURE", 0.0)
    max_completion_tokens: int = int(os.getenv("VISION_MAX_COMPLETION_TOKENS", "4096"))

    # Text-only backup models. They never see the photo: they only repair a malformed
    # answer from the vision model into the schema, using nothing but that answer.
    repair_models: tuple = _list("REPAIR_MODELS", "openai/gpt-oss-120b,openai/gpt-oss-20b")
    repair_reasoning_effort: str = os.getenv("REPAIR_REASONING_EFFORT", "low")

    # Provider-specific extras as JSON, merged into the vision request body.
    extra_body: dict = field(default_factory=lambda: json.loads(os.getenv("VISION_EXTRA_BODY", "{}") or "{}"))
    timeout_s: float = _float("VISION_TIMEOUT_S", 45)

    # off      = always call the model
    # fallback = if the model fails, serve the last result for the same photo, labelled as stored
    # always   = serve a stored result for a known photo without calling the model
    cache_mode: str = os.getenv("CACHE_MODE", "fallback")

    # Shows the "Simulate model outage" switch and accepts it on the API. Off unless set.
    demo_controls: bool = _bool("DEMO_CONTROLS", False)

    max_upload_mb: float = _float("MAX_UPLOAD_MB", 10)
    region: str = os.getenv("PRICING_REGION", "default")
    # Business policy owned by claims leadership, not a model setting.
    fast_track_max_usd: float = _float("FAST_TRACK_MAX_USD", 1500)
    review_max_components: int = int(os.getenv("FAST_TRACK_MAX_PANELS", "1"))

    data_dir: Path = Path(os.getenv("DATA_DIR", str(ROOT / "data")))
    cors_origins: tuple = _list("CORS_ORIGINS", "")

    @property
    def audit_dir(self) -> Path:
        return self.data_dir / "audit"

    @property
    def live(self) -> bool:
        return bool(self.api_key)


settings = Settings()
