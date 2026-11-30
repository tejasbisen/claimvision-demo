"""The whole flow in one place: image -> description -> price -> route.

`build_result` is pure (no network, no disk), which is what makes the pricing
and routing logic testable and lets the evaluation harness replay model output."""
from __future__ import annotations

import uuid
from typing import Optional

from . import store
from .config import Settings
from .pricing import PricingProvider, RateCardProvider
from .prompt import PROMPT_VERSION
from .schemas import VisionAssessment
from .triage import route
from .vision import VisionError, VisionInvalidOutput, assess_image

_pricing: Optional[PricingProvider] = None


def pricing() -> RateCardProvider:
    global _pricing
    if _pricing is None:
        _pricing = RateCardProvider()
    return _pricing  # type: ignore[return-value]


def build_result(vision: VisionAssessment, settings: Settings, precheck_issues: Optional[list] = None) -> dict:
    # Deterministic pre-checks are merged into the model's own list of issues.
    for issue in precheck_issues or []:
        if issue not in vision.image_issues:
            vision.image_issues.append(issue)
    estimate = pricing().estimate(vision, settings.region)
    triage = route(
        vision, estimate,
        fast_track_max_usd=settings.fast_track_max_usd,
        review_max_components=settings.review_max_components,
    )
    return {
        "routing": triage,
        "vehicle": vision.vehicle.model_dump(),
        "damage": {
            "visible": vision.damage_visible,
            "summary": vision.damage_summary,
            "components": [c.model_dump() for c in vision.components],
            "risk_flags": vision.risk_flags,
            "not_assessable": vision.not_assessable,
        },
        "image": {"usable": vision.image_usable, "issues": vision.image_issues},
        "estimate": estimate,
    }


async def analyze(settings: Settings, image: dict, source: str, use_cache: bool = True,
                  simulate_outage: bool = False) -> dict:
    request_id = uuid.uuid4().hex[:12]
    rate_card_version = pricing().version
    cached = None
    if use_cache and settings.cache_mode in ("fallback", "always"):
        cached = store.last_assessment_for(settings.audit_dir, image["sha256"], PROMPT_VERSION, rate_card_version)

    served_from, call_meta, error = "model", {}, None
    if cached and settings.cache_mode == "always":
        vision = VisionAssessment.model_validate(cached["vision"])
        served_from, call_meta = "stored_result", cached["meta"].get("call", {})
    else:
        try:
            vision, call_meta = await assess_image(settings, image["data_url"], simulate_outage=simulate_outage)
        except VisionError as exc:
            if not cached:
                raise
            # The model failed but we have seen this exact photo before, under the same
            # prompt and rate card: serve that answer and say so on screen.
            vision = VisionAssessment.model_validate(cached["vision"])
            served_from, call_meta = "stored_result", cached["meta"].get("call", {})
            error = ("The model's answer could not be used" if isinstance(exc, VisionInvalidOutput)
                     else "The vision model could not be reached")

    raw_vision = vision.model_dump()
    result = build_result(vision, settings, image.get("precheck_issues"))
    result["meta"] = {
        "request_id": request_id,
        "served_from": served_from,
        "stored_result_logged_at": cached.get("logged_at") if (cached and served_from != "model") else None,
        "model_error": error,
        "source": source,
        "image_sha256": image["sha256"],
        "image_px": [image["width"], image["height"]],
        "provenance": image["provenance"],
        "prompt_version": PROMPT_VERSION,
        "rate_card_version": rate_card_version,
        "call": call_meta,
    }
    store.log_assessment(settings.audit_dir, {"meta": result["meta"], "vision": raw_vision,
                                              "routing": result["routing"], "estimate": result["estimate"]})
    return result
