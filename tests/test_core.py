import io

import pytest
from PIL import Image

from app.config import Settings
from app.evalmetrics import colour_match, score_item, stability, summarise, text_match, unsided
from app.fetch import FetchRejected, check_url
from app.images import ImageRejected, prepare
from app.pipeline import build_result
from app.schemas import VisionAssessment
from app.triage import FAST, FIELD, RETAKE, REVIEW
from app.vision import extract_json
from tests import fixtures as fx

S = Settings()


def run(payload):
    return build_result(VisionAssessment.model_validate(payload), S)


# ---- schema: nothing is invented -------------------------------------------
def test_missing_confidence_stays_missing():
    payload = {**fx.MINOR, "components": [{k: v for k, v in fx.MINOR["components"][0].items() if k != "confidence"}]}
    comp = VisionAssessment.model_validate(payload).components[0]
    assert comp.confidence is None


def test_bad_box_is_dropped_and_aliases_normalised():
    v = VisionAssessment.model_validate(fx.UNKNOWN_VEHICLE)
    c = v.components[0]
    assert c.box_2d is None and c.panel == "front_left_door" and c.recommended_action == "pdr_or_buff"
    assert v.vehicle.make is None  # "unknown" is not a make


def test_unlisted_panel_becomes_other_and_is_not_priced():
    payload = {**fx.MINOR, "components": [{**fx.MINOR["components"][0], "panel": "roof rack"}]}
    r = run(payload)
    assert r["damage"]["components"][0]["panel"] == "other"
    assert r["estimate"]["estimate"] is None and r["estimate"]["unpriced_panels"] == ["roof rack"]
    assert r["routing"]["lane"] == REVIEW


def test_no_components_means_no_estimate():
    r = run({**fx.MINOR, "components": [], "damage_visible": False})
    assert r["estimate"]["estimate"] is None and r["estimate"]["line_items"] == []
    assert r["routing"]["lane"] == REVIEW


# ---- pricing ----------------------------------------------------------------
def test_minor_estimate_matches_rate_card_arithmetic():
    e = run(fx.MINOR)["estimate"]
    # rear bumper repair: 3.0h x 0.75 (minor) x $62 body + 3.0h x ($62 + $40) paint
    assert e["estimate"] == pytest.approx(3.0 * 0.75 * 62 + 3.0 * 102, abs=5)
    assert e["range"]["low"] <= e["estimate"] <= e["range"]["high"]


def test_premium_make_costs_more_for_parts():
    base = {**fx.SEVERE, "risk_flags": []}
    bmw = run(base)["estimate"]
    toyota = run({**base, "vehicle": {**base["vehicle"], "make": "Toyota"}})["estimate"]
    assert bmw["vehicle_tier"] == "premium" and bmw["parts_total"] > toyota["parts_total"]


def test_structural_flag_leaves_upper_bound_open():
    e = run(fx.SEVERE)["estimate"]
    assert e["range"]["high"] is None and e["range"]["high_is_open"] is True


def test_severe_damage_is_not_priced_down():
    payload = {**fx.MINOR, "components": [{**fx.MINOR["components"][0], "severity": "severe"}]}
    e = run(payload)["estimate"]
    assert e["range"]["low"] == pytest.approx(e["estimate"], abs=10)


def test_pricing_is_deterministic():
    assert run(fx.SEVERE)["estimate"] == run(fx.SEVERE)["estimate"]


# ---- routing ----------------------------------------------------------------
@pytest.mark.parametrize("payload,lane", [
    (fx.MINOR, FAST), (fx.SEVERE, FIELD), (fx.NOT_A_CAR, RETAKE), (fx.UNKNOWN_VEHICLE, REVIEW),
])
def test_lanes(payload, lane):
    r = run(payload)["routing"]
    assert r["lane"] == lane and r["reasons"] and r["human_confirmation_required"]


def test_fast_track_blocked_by_low_confidence_or_limit():
    low = {**fx.MINOR, "components": [{**fx.MINOR["components"][0], "confidence": "low"}]}
    assert run(low)["routing"]["lane"] == REVIEW
    tight = build_result(VisionAssessment.model_validate(fx.MINOR), Settings(fast_track_max_usd=100))
    assert tight["routing"]["lane"] == REVIEW


def test_precheck_issue_forces_review():
    r = build_result(VisionAssessment.model_validate(fx.MINOR), S, ["too_dark"])
    assert r["routing"]["lane"] == REVIEW and "too_dark" in r["image"]["issues"]


# ---- intake -----------------------------------------------------------------
def _jpeg(size=(800, 600), colour=(120, 120, 120)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "JPEG")
    return buf.getvalue()


def test_prepare_accepts_image_and_flags_dark_and_small():
    ok = prepare(_jpeg(), 10_000_000)
    assert ok["data_url"].startswith("data:image/jpeg;base64,") and ok["precheck_issues"] == []
    assert len(ok["sha256"]) == 64 and ok["provenance"]["has_exif"] is False
    assert "too_dark" in prepare(_jpeg(colour=(5, 5, 5)), 10_000_000)["precheck_issues"]
    assert "low_resolution" in prepare(_jpeg(size=(300, 200)), 10_000_000)["precheck_issues"]


def test_prepare_rejects_non_images_and_oversize():
    with pytest.raises(ImageRejected):
        prepare(b"<html>not an image</html>", 10_000_000)
    with pytest.raises(ImageRejected):
        prepare(_jpeg(), 100)


@pytest.mark.parametrize("url,ip", [
    ("http://169.254.169.254/latest/meta-data/", "169.254.169.254"),
    ("http://localhost:8000/api/health", "127.0.0.1"),
    ("https://intranet.example/x.jpg", "10.0.0.5"),
    ("http://[::1]/x.jpg", "::1"),
])
def test_internal_addresses_are_refused(url, ip):
    with pytest.raises(FetchRejected):
        check_url(url, resolver=lambda host: [ip])


def test_bad_schemes_refused_and_public_allowed():
    for bad in ("file:///etc/passwd", "ftp://example.com/a.jpg", "https://user:pw@example.com/a.jpg"):
        with pytest.raises(FetchRejected):
            check_url(bad, resolver=lambda h: ["93.184.216.34"])
    assert check_url("https://example.com/a.jpg", resolver=lambda h: ["93.184.216.34"])


def test_extract_json_handles_think_blocks_and_fences():
    assert extract_json('<think>hmm {"x": 1}</think>\n```json\n{"a": 2}\n```') == {"a": 2}
    with pytest.raises(ValueError):
        extract_json("no json here")


# ---- scoring ----------------------------------------------------------------
def test_matchers():
    assert text_match("Mercedes-Benz", "mercedes benz") and text_match("F150", "F-150")
    assert text_match("Honda", "Toyota") is False and text_match("Honda", None) is None
    assert colour_match("Metallic Silver", "grey") and colour_match("Navy blue", "red") is False
    assert unsided("front_left_fender") == "front_fender" and unsided("left_mirror") == "mirror"
    assert unsided("rear_bumper") == "rear_bumper"


def test_score_and_summarise():
    good = score_item(run(fx.MINOR), {"make": "Toyota", "model": "Camry", "colour": "silver", "panels": ["rear_bumper"],
                                      "actions": {"rear_bumper": "repair_refinish"}, "final_repair_cost": 450,
                                      "expected_lane": FAST})
    assert good["make_ok"] and good["panels"]["exact"] and good["lane_ok"] and good["in_range"]
    assert good["action_agreement"] == 1.0 and not good["unsafe_fast_track"]

    risky = score_item(run(fx.MINOR), {"panels": ["rear_bumper", "trunk_lid"], "final_repair_cost": 2400, "expected_lane": FIELD})
    assert risky["unsafe_fast_track"] and risky["signed_pct_error"] < 0 and risky["panels"]["recall"] == 0.5

    swap = score_item(run({**fx.MINOR, "components": [{**fx.MINOR["components"][0], "panel": "front_left_fender"}]}),
                      {"panels": ["front_right_fender"]})
    assert swap["side_swap"] is True

    s = summarise([good, risky, swap])
    assert s["n"] == 3 and s["routing"]["unsafe_fast_track_rate"] == 0.5 and s["cost"]["n"] == 2
    assert s["vehicle"]["make_accuracy"] == 1.0  # only the labelled row counts


def test_stability():
    same = stability([run(fx.MINOR), run(fx.MINOR), run(fx.MINOR)])
    assert same["stable"] and same["panel_set_agreement"] == 1.0 and same["estimate_spread_pct"] == 0
    mixed = stability([run(fx.MINOR), run(fx.SEVERE)])
    assert not mixed["stable"] and not mixed["lane_consistent"]
