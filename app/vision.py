"""Model client. Speaks the OpenAI chat-completions format over plain async HTTP,
so it never blocks the server while waiting and the host is a config value.

Model roles, from the approved list:
  qwen/qwen3.8-27b      reads the photo. The only approved model that accepts images.
  openai/gpt-oss-120b   backup: repairs a malformed answer into the schema. Text only.
  openai/gpt-oss-20b    second backup for the same repair step.

The backups never see the photo, so they cannot replace the vision model. If the
vision model is unreachable, the caller serves a stored result or a clear error."""
from __future__ import annotations

import json
import re
import time

from pydantic import ValidationError

from .config import Settings
from .prompt import SYSTEM_PROMPT, USER_PROMPT
from .schemas import VisionAssessment


class VisionError(RuntimeError):
    """Base class. The message is for the server log, not the browser."""


class VisionUnavailable(VisionError):
    """The vision model could not be reached: network, timeout, auth, rate limit, outage."""


class VisionInvalidOutput(VisionError):
    """The vision model answered, but no usable answer survived retry and repair."""


REPAIR_PROMPT = """You convert another model's description of a vehicle-damage photo into one JSON \
object that matches the schema below. You cannot see the photo.

Use only facts stated in the text you are given. If something is not stated, use null, false or an \
empty list. Never add a damaged panel, a risk flag or a vehicle detail that the text does not state. \
If the text is empty or unreadable, return {"image_usable": false, "image_issues": [], \
"damage_visible": false, "components": [], "risk_flags": [], "not_assessable": []}.

Return the JSON object only.

Schema and rules the original model was given:
""" + SYSTEM_PROMPT


def extract_json(text: str) -> dict:
    """Reasoning models may wrap the answer in <think> blocks or code fences."""
    cleaned = re.sub(r"<think>.*?</think>", "", text or "", flags=re.DOTALL).strip()
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("no JSON object in model output")
    return json.loads(cleaned[start : end + 1])


def _add_usage(total: dict, usage: dict) -> dict:
    for key in ("prompt_tokens", "completion_tokens", "total_tokens"):
        total[key] = total.get(key, 0) + int(usage.get(key) or 0)
    return total


async def _call(settings: Settings, body: dict) -> tuple[str, dict, str]:
    """One chat-completions request. Returns (content, usage, finish_reason).
    Any transport or HTTP failure is VisionUnavailable."""
    import httpx

    try:
        async with httpx.AsyncClient(timeout=settings.timeout_s) as client:
            resp = await client.post(
                settings.api_base.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {settings.api_key}"},
                json=body,
            )
    except httpx.HTTPError as exc:
        raise VisionUnavailable(f"{body['model']}: {exc.__class__.__name__}: {exc}") from exc
    if resp.status_code != 200:
        raise VisionUnavailable(f"{body['model']}: HTTP {resp.status_code} {resp.text[:300]}")
    payload = resp.json()
    choice = payload["choices"][0]
    return choice["message"].get("content") or "", payload.get("usage") or {}, choice.get("finish_reason") or ""


def _vision_body(settings: Settings, messages: list) -> dict:
    body = {
        "model": settings.vision_model,
        "messages": messages,
        "temperature": settings.temperature,
        "max_completion_tokens": settings.max_completion_tokens,
        "response_format": {"type": "json_object"},
    }
    if settings.reasoning_effort:
        body["reasoning_effort"] = settings.reasoning_effort
    if settings.reasoning_format:
        body["reasoning_format"] = settings.reasoning_format
    body.update(settings.extra_body)
    return body


def _validate(text: str) -> VisionAssessment:
    return VisionAssessment.model_validate(extract_json(text))


async def assess_image(settings: Settings, data_url: str, *, simulate_outage: bool = False,
                       call=_call) -> tuple[VisionAssessment, dict]:
    """Returns the validated assessment and call metadata:
    model, repaired_by, attempts, latency_ms, usage (vision model), repair_usage, finish_reason."""
    if simulate_outage:
        raise VisionUnavailable("Simulated outage (demo control)")
    if not settings.api_key:
        raise VisionUnavailable("No API key configured. Set GROQ_API_KEY.")

    started = time.perf_counter()
    meta = {"model": settings.vision_model, "repaired_by": None, "attempts": 0,
            "usage": {}, "repair_usage": {}, "finish_reason": None}
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": [
            {"type": "text", "text": USER_PROMPT},
            {"type": "image_url", "image_url": {"url": data_url}},
        ]},
    ]

    def done(assessment: VisionAssessment) -> tuple[VisionAssessment, dict]:
        meta["latency_ms"] = round((time.perf_counter() - started) * 1000)
        return assessment, meta

    # 1 and 2: the vision model, with one self-correction. VisionUnavailable propagates.
    convo, raw, problem = messages, "", ""
    for _ in range(2):
        meta["attempts"] += 1
        raw, usage, finish = await call(settings, _vision_body(settings, convo))
        _add_usage(meta["usage"], usage)
        meta["finish_reason"] = finish
        try:
            return done(_validate(raw))
        except (ValueError, ValidationError) as exc:
            problem = ("output was cut off at the token limit; " if finish == "length" else "") + str(exc)[:500]
            convo = messages + [
                {"role": "assistant", "content": raw[:4000]},
                {"role": "user", "content": f"That did not match the schema: {problem}\nReturn the corrected JSON object only."},
            ]

    # 3: text-only backups repair the vision model's own words. They cannot add facts.
    for model in settings.repair_models:
        body = {
            "model": model,
            "messages": [
                {"role": "system", "content": REPAIR_PROMPT},
                {"role": "user", "content": f"Problem with the original answer: {problem}\n\nText to convert:\n{raw[:8000]}"},
            ],
            "temperature": 0,
            "max_completion_tokens": 2048,
            "response_format": {"type": "json_object"},
            "reasoning_effort": settings.repair_reasoning_effort,
        }
        try:
            fixed, usage, _ = await call(settings, body)
        except VisionUnavailable:
            continue  # try the next backup
        _add_usage(meta["repair_usage"], usage)
        try:
            assessment = _validate(fixed)
        except (ValueError, ValidationError):
            continue
        meta["repaired_by"] = model
        return done(assessment)

    raise VisionInvalidOutput(f"{settings.vision_model}: unusable answer after retry and repair: {problem}")
