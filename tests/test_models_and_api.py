"""Model roles, the repair backup, stored-result fallback, the UI contract and the
Evaluation-tab summary. No network: every model call is a fake."""
import asyncio
import json

import pytest

from app import pipeline
from app.config import Settings
from app.evalmetrics import stability
from app.images import prepare
from app.pipeline import build_result
from app.presenter import present, present_consistency
from app.schemas import VisionAssessment
from app.summary import labelled_report, usage_summary
from app.vision import VisionInvalidOutput, VisionUnavailable, assess_image
from tests import fixtures as fx
from tests.test_core import _jpeg

GOOD = json.dumps(fx.MINOR)
USAGE = {"prompt_tokens": 2950, "completion_tokens": 400, "total_tokens": 3350}


def settings(tmp_path=None, **kw):
    base = {"api_key": "test-key"}
    if tmp_path is not None:
        base["data_dir"] = tmp_path
    return Settings(**{**base, **kw})


class FakeModels:
    """Scripted responses per model. Each entry is text to return, or an exception to raise."""

    def __init__(self, script):
        self.script = {k: list(v) for k, v in script.items()}
        self.bodies = []

    async def __call__(self, _settings, body):
        self.bodies.append(body)
        item = self.script[body["model"]].pop(0)
        if isinstance(item, Exception):
            raise item
        return item, USAGE, "stop"


def run(coro):
    return asyncio.run(coro)


# ---- model roles ----------------------------------------------------------
def test_qwen_reads_the_photo_with_demo_settings():
    fake = FakeModels({"qwen/qwen3.8-27b": [GOOD]})
    assessment, meta = run(assess_image(settings(), "data:image/jpeg;base64,xx", call=fake))
    body = fake.bodies[0]
    assert body["model"] == "qwen/qwen3.8-27b"
    assert body["reasoning_effort"] == "none" and body["reasoning_format"] == "hidden"
    assert body["max_completion_tokens"] == 4096 and body["response_format"] == {"type": "json_object"}
    assert any(part.get("type") == "image_url" for part in body["messages"][1]["content"])
    assert meta["repaired_by"] is None and meta["attempts"] == 1 and assessment.vehicle.make == "Toyota"


def test_qwen_self_corrects_once_before_any_backup():
    fake = FakeModels({"qwen/qwen3.8-27b": ["not json", GOOD]})
    _, meta = run(assess_image(settings(), "data:x", call=fake))
    assert meta["attempts"] == 2 and meta["repaired_by"] is None
    assert meta["usage"]["prompt_tokens"] == 2 * 2950


def test_gpt_oss_repairs_text_and_never_sees_the_photo():
    broken = GOOD[:-40]  # cut off mid-JSON, as when the token limit is hit
    fake = FakeModels({"qwen/qwen3.8-27b": [broken, broken], "openai/gpt-oss-120b": [GOOD]})
    assessment, meta = run(assess_image(settings(), "data:image/jpeg;base64,SECRET", call=fake))
    repair_body = fake.bodies[-1]
    assert meta["repaired_by"] == "openai/gpt-oss-120b" and assessment.components
    assert "SECRET" not in json.dumps(repair_body) and "image_url" not in json.dumps(repair_body)
    assert "Never add a damaged panel" in repair_body["messages"][0]["content"]
    assert meta["repair_usage"]["prompt_tokens"] == 2950


def test_second_backup_used_when_first_is_down():
    fake = FakeModels({"qwen/qwen3.8-27b": ["x", "x"],
                       "openai/gpt-oss-120b": [VisionUnavailable("down")],
                       "openai/gpt-oss-20b": [GOOD]})
    _, meta = run(assess_image(settings(), "data:x", call=fake))
    assert meta["repaired_by"] == "openai/gpt-oss-20b"


def test_all_repair_paths_fail_is_invalid_output():
    fake = FakeModels({"qwen/qwen3.8-27b": ["x", "x"], "openai/gpt-oss-120b": ["still not json"],
                       "openai/gpt-oss-20b": ['{"image_usable": true}']})  # missing required fields
    with pytest.raises(VisionInvalidOutput):
        run(assess_image(settings(), "data:x", call=fake))


def test_unreachable_vision_model_is_not_replaced_by_a_text_model():
    fake = FakeModels({"qwen/qwen3.8-27b": [VisionUnavailable("timeout")]})
    with pytest.raises(VisionUnavailable):
        run(assess_image(settings(), "data:x", call=fake))
    assert [b["model"] for b in fake.bodies] == ["qwen/qwen3.8-27b"]


def test_no_key_and_simulated_outage_never_call_a_model():
    fake = FakeModels({})
    with pytest.raises(VisionUnavailable):
        run(assess_image(settings(api_key=""), "data:x", call=fake))
    with pytest.raises(VisionUnavailable):
        run(assess_image(settings(), "data:x", simulate_outage=True, call=fake))
    assert fake.bodies == []


# ---- stored-result fallback -------------------------------------------------
def test_stored_result_served_when_model_fails_and_labelled(tmp_path, monkeypatch):
    s = settings(tmp_path)
    image = prepare(_jpeg(), 10_000_000)

    async def ok(_s, _url, simulate_outage=False):
        if simulate_outage:
            raise VisionUnavailable("Simulated outage (demo control)")
        return VisionAssessment.model_validate(fx.MINOR), {"model": "qwen/qwen3.8-27b", "usage": USAGE,
                                                           "repaired_by": None, "latency_ms": 900}

    monkeypatch.setattr(pipeline, "assess_image", ok)
    first = run(pipeline.analyze(s, image, "upload"))
    again = run(pipeline.analyze(s, image, "upload", simulate_outage=True))
    assert first["meta"]["served_from"] == "model" and again["meta"]["served_from"] == "stored_result"
    shown = present(again, s.fast_track_max_usd)
    assert shown["served_from_store"] and "could not be reached" in shown["store_banner"]
    assert shown["triage"]["lane"] == first["routing"]["lane"]

    other = prepare(_jpeg(colour=(30, 90, 160)), 10_000_000)  # never seen: no fallback
    with pytest.raises(VisionUnavailable):
        run(pipeline.analyze(s, other, "upload", simulate_outage=True))


# ---- UI contract --------------------------------------------------------------
def _result(payload, **meta):
    r = build_result(VisionAssessment.model_validate(payload), Settings())
    r["meta"] = {"request_id": "abcdef123456", "served_from": "model", "image_sha256": "ab" * 32,
                 "prompt_version": "p", "rate_card_version": "rc", "provenance": {},
                 "call": {"model": "qwen/qwen3.8-27b", "usage": USAGE, "latency_ms": 1200}, **meta}
    return r


def test_presenter_matches_what_the_front_end_reads():
    shown = present(_result(fx.MINOR), 1500)
    assert shown["assessment_id"] == "CLM-ABCDEF12"
    assert shown["triage"]["lane"] == "FAST_TRACK" and shown["triage"]["payment_authorized"] is False
    comp = shown["damage"]["components"][0]
    assert comp["confidence"] == "high" and comp["box_2d"] == [520, 120, 760, 480]
    est = shown["estimate"]
    assert est["display_range"].startswith("Scenario range") and est["line_items"][0]["line_total_usd"] > 0
    assert shown["audit_meta"]["image_stored"] is False and shown["audit_meta"]["usage"]["prompt_tokens"] == 2950


def test_presenter_never_invents_values():
    shown = present(_result(fx.UNKNOWN_VEHICLE), 1500)
    assert shown["vehicle"]["make"] == "Not identified"
    comp = shown["damage"]["components"][0]
    assert comp["box_2d"] is None  # the model's box was malformed: dropped, not replaced
    assert shown["triage"]["lane"] == "DESK_REVIEW"
    retake = present(_result(fx.NOT_A_CAR), 1500)
    assert retake["estimate"] is None and retake["damage"]["components"] == []
    severe = present(_result(fx.SEVERE), 1500)
    assert severe["estimate"]["high_usd"] is None and "Upper bound cannot be set" in severe["estimate"]["display_range"]


def test_consistency_verdict_is_plain():
    same = present_consistency(stability([_result(fx.MINOR)] * 3), [_result(fx.MINOR)] * 3)
    assert same["stable"] and same["verdict"] == "Same answer all 3 times" and same["lane_agreement_pct"] == 100
    runs = [_result(fx.MINOR), _result(fx.MINOR), _result(fx.SEVERE)]
    mixed = present_consistency(stability(runs), runs)
    assert not mixed["stable"] and "lane matched in 2 of 3 runs" in mixed["verdict"]


# ---- Evaluation tab -----------------------------------------------------------
def test_usage_summary_costs_each_model_at_its_own_price(tmp_path):
    audit = tmp_path / "audit"
    audit.mkdir()
    rows = [
        {"meta": {"served_from": "model", "source": "upload",
                  "call": {"model": "qwen/qwen3.8-27b", "usage": USAGE,
                           "repaired_by": "openai/gpt-oss-120b", "repair_usage": {"prompt_tokens": 1500, "completion_tokens": 300}}},
         "routing": {"lane": "FAST_TRACK"}},
        {"meta": {"served_from": "stored_result", "source": "upload", "call": {"model": "qwen/qwen3.8-27b", "usage": USAGE}},
         "routing": {"lane": "FAST_TRACK"}},
        {"meta": {"served_from": "model", "source": "upload:stability", "call": {"model": "qwen/qwen3.8-27b", "usage": USAGE}},
         "routing": {"lane": "DESK_REVIEW"}},
    ]
    (audit / "assessments.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    (audit / "feedback.jsonl").write_text(json.dumps({"decision_type": "SOMETHING_IS_WRONG"}) + "\n"
                                          + json.dumps({"decision_type": "CONFIRMED"}))
    s = usage_summary(audit, tmp_path / "none.json")
    qwen = (2950 * 0.80 + 400 * 4.00) / 1e6
    assert s["tokens"]["estimated_cost_usd"] == pytest.approx(2 * qwen + (1500 * 0.15 + 300 * 0.75) / 1e6, abs=1e-5)
    assert s["total_assessments"] == 2 and s["stored_fallback_count"] == 1
    assert s["agreement_rate"] == 0.5 and s["labelled_set_report"]["status"] == "AWAITING_PHASE_0_DATA"


def test_labelled_report_reads_latest_run(tmp_path):
    report = {"label": "baseline", "model": "qwen/qwen3.8-27b", "prompt_version": "p", "created_at": "t", "errors": 0,
              "summary": {"n": 10, "routing": {"unsafe_fast_track_rate": 0.1, "lane_agreement": 0.8},
                          "damage": {"side_swap_rate": 0.2}, "cost": {"median_abs_pct_error": 0.25}}}
    path = tmp_path / "latest.json"
    path.write_text(json.dumps(report))
    rep = labelled_report(path)
    assert rep["status"] == "AVAILABLE" and rep["metrics"]["unsafe_fast_track_rate"] == 0.1


# ---- HTTP layer (runs where FastAPI is installed) ---------------------------------
def test_http_endpoints(tmp_path, monkeypatch):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    from app import main

    monkeypatch.setattr(main, "settings", settings(tmp_path))

    async def ok(_s, _url, simulate_outage=False):
        return VisionAssessment.model_validate(fx.MINOR), {"model": "qwen/qwen3.8-27b", "usage": USAGE}

    monkeypatch.setattr(pipeline, "assess_image", ok)
    client = TestClient(main.app)
    assert client.get("/api/health").json()["vision_model"] == "qwen/qwen3.8-27b"
    r = client.post("/api/analyze", files={"file": ("a.jpg", _jpeg(), "image/jpeg")})
    assert r.status_code == 200 and r.json()["triage"]["lane"] == "FAST_TRACK"
    assert client.post("/api/analyze", files={"file": ("a.txt", b"hello", "text/plain")}).status_code == 400
    assert client.post("/api/analyze", data={"image_url": "http://localhost:8000/api/health"}).status_code == 400
    body = r.json()
    fb = client.post("/api/feedback", json={"assessment_id": body["assessment_id"], "image_sha256": body["audit_meta"]["image_sha256"],
                                            "decision_type": "CONFIRMED", "original_lane": "FAST_TRACK"})
    assert fb.status_code == 200
    assert client.get("/api/evaluation/summary").json()["feedback_count"] == 1
