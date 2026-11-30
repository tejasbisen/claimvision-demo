"""Turns a pipeline result into the JSON the React front end reads.

Pure functions, no I/O, so the shape the UI depends on is unit tested. Nothing
here invents a value: a missing confidence stays None, a missing box stays None,
and an unidentified make is shown as "Not identified" rather than guessed."""
from __future__ import annotations

from typing import Optional

NOT_IDENTIFIED = "Not identified"
HUMAN_NOTICE = "No payment is authorised. An adjuster confirms every decision."

# Always true of a single exterior photo, whatever the model says.
STANDING_LIMITS = [
    "Damage behind an intact panel: reinforcement bars, brackets, frame rails",
    "Sensor and camera alignment: needs a scan and calibration, not a photo",
    "Suspension and wheel alignment",
    "Damage on sides of the vehicle the photo does not show",
]

RISK_LABELS = {
    "airbag_deployed": "Airbag deployment visible",
    "structural_crush": "Deformation appears to extend behind the outer panel",
    "wheel_or_suspension": "Wheel or suspension involvement",
    "fluid_leak": "Fluid leak visible",
    "adas_sensor_zone": "Damage in a sensor zone; calibration may be needed",
    "possible_total_loss": "Possible total loss",
}


ACTION_LABELS = {
    "pdr_or_buff": "Paintless repair or buff",
    "repair_refinish": "Repair and refinish",
    "replace_refinish": "Replace and refinish",
}


def _words(value: str) -> str:
    return (value or "").replace("_", " ")


def _label(value: str) -> str:
    text = _words(value)
    return text[:1].upper() + text[1:]


def _usd(value: Optional[float]) -> str:
    return f"${value:,.0f}"


def assessment_id(request_id: str) -> str:
    return "CLM-" + request_id[:8].upper()


def present_estimate(est: dict) -> Optional[dict]:
    if est.get("estimate") is None:
        return None
    rng = est["range"]
    if rng["high_is_open"]:
        display = f"From {_usd(rng['low'])}. Upper bound cannot be set from one photo"
    else:
        display = f"Scenario range {_usd(rng['low'])} to {_usd(rng['high'])}"
    rates = est["rates"]
    how = (
        "The vision model only describes the damage: panel, damage type, severity, repair or replace. "
        f"Every dollar comes from data/rate_card.json ({est['rate_card_version']}): parts at the "
        f"{est['vehicle_tier']} tier, body labour ${rates['body_rate']:.0f}/h, paint ${rates['paint_rate']:.0f}/h "
        f"plus ${rates['paint_materials_rate']:.0f}/h materials. The rate card values are placeholders until the "
        "carrier's estimating platform is connected. " + rng["basis"]
    )
    return {
        "rate_card_version": est["rate_card_version"],
        "vehicle_tier": est["vehicle_tier"],
        "line_items": [{
            "panel": l["panel"],
            "panel_label": _label(l["panel"]),
            "damage_type": l["damage_type"],
            "severity": l["severity"],
            "action": l["action"],
            "action_label": ACTION_LABELS.get(l["action"], _label(l["action"])),
            "part_usd": l["parts"],
            "body_hours": l["body_hours"],
            "body_usd": l["body_cost"],
            "paint_hours": l["paint_hours"],
            "paint_usd": l["paint_cost"],
            "line_total_usd": l["total"],
        } for l in est["line_items"]],
        "parts_total_usd": est["parts_total"],
        "body_labor_total_usd": est["body_total"],
        "paint_total_usd": est["paint_total"],
        "point_estimate_usd": est["estimate"],
        "low_usd": rng["low"],
        "high_usd": rng["high"],
        "upper_bound_suppressed": rng["high_is_open"],
        "display_range": display,
        "how_its_built": how,
        "assumptions": est["assumptions"],
        "excluded": est["excluded"],
    }


def present(result: dict, fast_track_max_usd: float) -> dict:
    meta, vehicle, damage = result["meta"], result["vehicle"], result["damage"]
    call = meta.get("call") or {}
    usable = result["image"]["usable"] and "not_a_vehicle" not in result["image"]["issues"]
    estimate = present_estimate(result["estimate"]) if usable else None

    banner = None
    if meta["served_from"] != "model":
        when = meta.get("stored_result_logged_at") or "an earlier run"
        reason = meta.get("model_error") or "Stored result served without calling the model"
        banner = f"{reason}. Showing the stored result for this photo from {when}."

    limitations = [_label(x) for x in damage["not_assessable"]] + [
        x for x in STANDING_LIMITS if x.lower() not in {d.lower() for d in damage["not_assessable"]}
    ]
    if estimate:
        limitations += ["Not in the estimate: " + ", ".join(estimate["excluded"])]

    return {
        "assessment_id": assessment_id(meta["request_id"]),
        "served_from_store": meta["served_from"] != "model",
        "store_banner": banner,
        "fast_track_max_usd": fast_track_max_usd,
        "triage": {
            "lane": result["routing"]["lane"],
            "lane_label": result["routing"]["label"],
            "reasons": result["routing"]["reasons"],
            "payment_authorized": False,
            "human_confirmation_notice": HUMAN_NOTICE,
        },
        "vehicle": {
            "make": vehicle.get("make") or NOT_IDENTIFIED,
            "model": vehicle.get("model") or NOT_IDENTIFIED,
            "colour": vehicle.get("colour") or NOT_IDENTIFIED,
            "year_range": vehicle.get("year_range"),
            "basis": vehicle.get("basis") or ("No identifying badge or trim visible" if usable else "Photo not assessed"),
            "confidence": vehicle.get("confidence"),
        },
        "damage": {
            "summary": damage["summary"] or ("No damage identified in this photo." if usable
                                             else "Photo not usable for assessment."),
            "has_risk_flag": bool(damage["risk_flags"]),
            "risk_flags": damage["risk_flags"],
            "risk_reasons": [RISK_LABELS.get(f, _label(f)) for f in damage["risk_flags"]],
            "components": [{
                "panel": c["panel"],
                "panel_label": _label(c.get("panel_raw") if c["panel"] == "other" and c.get("panel_raw") else c["panel"]),
                "damage_type": c["damage_type"],
                "severity": c["severity"],
                "recommended_action": c["recommended_action"],
                "confidence": c.get("confidence"),
                "box_2d": c.get("box_2d"),
                "evidence": c.get("evidence"),
            } for c in damage["components"]] if usable else [],
        },
        "image": result["image"],
        "estimate": estimate,
        "limitations": limitations,
        "audit_meta": {
            "request_id": meta["request_id"],
            "image_sha256": meta["image_sha256"],
            "image_stored": False,
            "model": call.get("model"),
            "repaired_by": call.get("repaired_by"),
            "latency_ms": call.get("latency_ms"),
            "prompt_version": meta["prompt_version"],
            "rate_card_version": meta["rate_card_version"],
            "usage": {
                "prompt_tokens": int((call.get("usage") or {}).get("prompt_tokens") or 0),
                "completion_tokens": int((call.get("usage") or {}).get("completion_tokens") or 0),
            },
            "repair_usage": call.get("repair_usage") or {},
            "provenance": meta.get("provenance"),
        },
    }


def present_consistency(summary: dict, results: list[dict]) -> dict:
    n = summary["runs"]
    lanes = summary["lanes"]
    top_lane = max(set(lanes), key=lanes.count)
    lane_hits = lanes.count(top_lane)
    if summary["stable"]:
        verdict = f"Same answer all {n} times"
    else:
        parts = [f"lane matched in {lane_hits} of {n} runs"]
        if not summary["vehicle_id_consistent"]:
            parts.append("vehicle identification changed")
        if summary["panel_set_agreement"] is not None and summary["panel_set_agreement"] < 1:
            parts.append(f"panel overlap {round(summary['panel_set_agreement'] * 100)}%")
        if summary["estimate_spread_pct"] is not None and summary["estimate_spread_pct"] > 0.10:
            parts.append(f"estimates spread {round(summary['estimate_spread_pct'] * 100)}% of the median")
        verdict = "Answers differed: " + ", ".join(parts)
    return {
        "stable": summary["stable"],
        "verdict": verdict,
        "runs_executed": n,
        "lane_agreement_pct": round(lane_hits / n * 100),
        "panel_agreement_pct": round((summary["panel_set_agreement"] or 0) * 100),
        "estimate_spread_pct": None if summary["estimate_spread_pct"] is None else round(summary["estimate_spread_pct"] * 100),
        "runs": [{
            "run": i + 1,
            "lane": r["routing"]["lane"],
            "lane_label": r["routing"]["label"],
            "vehicle": " ".join(x for x in (r["vehicle"].get("make"), r["vehicle"].get("model")) if x) or NOT_IDENTIFIED,
            "panels": sorted(c["panel"] for c in r["damage"]["components"]),
            "estimate_usd": r["estimate"].get("estimate"),
            "tokens": sum(int(((r["meta"].get("call") or {}).get("usage") or {}).get(k) or 0)
                          for k in ("prompt_tokens", "completion_tokens")),
        } for i, r in enumerate(results)],
    }
