"""HTTP layer. Thin on purpose: validation and wiring only. In production the
React build is served from frontend/dist by this same process, or by nginx."""
from __future__ import annotations

import asyncio
import logging
from typing import Literal, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import store
from .config import ROOT, settings
from .evalmetrics import stability
from .fetch import FetchRejected, fetch_image
from .images import ImageRejected, prepare
from .pipeline import analyze, pricing
from .presenter import present, present_consistency
from .prompt import PROMPT_VERSION
from .summary import usage_summary
from .vision import VisionError, VisionInvalidOutput

log = logging.getLogger("claimvision")
app = FastAPI(title="ClaimVision prototype", version="3.0.0")

if settings.cors_origins:  # same-origin by default; opt in to named origins only
    app.add_middleware(CORSMiddleware, allow_origins=list(settings.cors_origins),
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

MAX_BYTES = int(settings.max_upload_mb * 1024 * 1024)
STABILITY_RUNS = 3
LANE_NAMES = ("FAST_TRACK", "DESK_REVIEW", "PHYSICAL_INSPECTION", "RETAKE_PHOTO")


async def _load_image(file: Optional[UploadFile], image_url: Optional[str]) -> tuple[dict, str]:
    if file is None and not (image_url or "").strip():
        raise HTTPException(400, "Upload a photo or paste an image link.")
    try:
        if file is not None:
            raw = await file.read(MAX_BYTES + 1)
            return prepare(raw, MAX_BYTES), "upload"
        raw = await fetch_image(image_url.strip(), MAX_BYTES)  # type: ignore[union-attr]
        return prepare(raw, MAX_BYTES), "url"
    except (ImageRejected, FetchRejected) as exc:
        raise HTTPException(400, str(exc)) from exc


def _model_failure(exc: VisionError) -> HTTPException:
    # Full detail goes to the server log; the browser gets a message it can act on.
    log.error("vision call failed: %s", exc)
    if isinstance(exc, VisionInvalidOutput):
        return HTTPException(502, "The vision model answered, but its answer could not be used even after a retry "
                                  "and repair. Try again, or use a clearer photo.")
    return HTTPException(503, "The vision model could not be reached, and this photo has not been assessed "
                              "before. Try again, or check GROQ_API_KEY and the model name in .env.")


@app.get("/api/health")
def health() -> dict:
    return {
        "status": "ok",
        "live_model": settings.live,
        "vision_model": settings.vision_model,
        "repair_models": list(settings.repair_models),
        "reasoning_effort": settings.reasoning_effort,
        "demo_controls": settings.demo_controls,
        "cache_mode": settings.cache_mode,
        "prompt_version": PROMPT_VERSION,
        "rate_card_version": pricing().version,
        "fast_track_max_usd": settings.fast_track_max_usd,
    }


@app.post("/api/analyze")
async def analyze_endpoint(file: Optional[UploadFile] = File(None), image_url: Optional[str] = Form(None),
                           simulate_outage: bool = Form(False)) -> dict:
    image, source = await _load_image(file, image_url)
    try:
        result = await analyze(settings, image, source,
                               simulate_outage=simulate_outage and settings.demo_controls)
    except VisionError as exc:
        raise _model_failure(exc) from exc
    return present(result, settings.fast_track_max_usd)


@app.post("/api/evaluate/consistency")
async def consistency_endpoint(file: Optional[UploadFile] = File(None),
                               image_url: Optional[str] = Form(None)) -> dict:
    """The same photo through the model three times, in parallel, ignoring stored
    results, and how much the answers agree."""
    image, source = await _load_image(file, image_url)
    try:
        results = await asyncio.gather(*[
            analyze(settings, image, f"{source}:stability", use_cache=False) for _ in range(STABILITY_RUNS)
        ])
    except VisionError as exc:
        raise _model_failure(exc) from exc
    return present_consistency(stability(list(results)), list(results))


class FeedbackRequest(BaseModel):
    assessment_id: str = Field(min_length=6, max_length=40)
    image_sha256: str = Field(min_length=64, max_length=64)
    decision_type: Literal["CONFIRMED", "SOMETHING_IS_WRONG"]
    original_lane: Literal[LANE_NAMES]  # type: ignore[valid-type]
    corrected_lane: Optional[Literal[LANE_NAMES]] = None  # type: ignore[valid-type]
    original_estimate_usd: Optional[float] = Field(default=None, ge=0, le=1_000_000)
    adjuster_estimate_usd: Optional[float] = Field(default=None, ge=0, le=1_000_000)
    adjuster_note: str = Field(default="", max_length=1000)


@app.post("/api/feedback")
def feedback(req: FeedbackRequest) -> dict:
    """An adjuster's decision. Each one is a labelled example for the evaluation set."""
    store.log_feedback(settings.audit_dir, req.model_dump())
    return {"status": "saved"}


@app.get("/api/evaluation/summary")
def evaluation_summary() -> dict:
    return usage_summary(settings.audit_dir, ROOT / "eval" / "reports" / "latest.json")


FRONTEND_DIST = ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    app.mount("/", StaticFiles(directory=str(FRONTEND_DIST), html=True), name="static")
