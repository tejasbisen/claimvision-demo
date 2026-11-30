"""Counts for the Evaluation tab, computed from the audit log and the latest
labelled-set report. Pure apart from reading files, so it is unit tested."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from . import store

# Groq list prices per million tokens (input, output), checked November 2026.
# Used only to show measured spend; change them here if Groq's prices change.
MODEL_PRICES = {
    "qwen/qwen3.8-27b": (0.80, 4.00),
    "openai/gpt-oss-120b": (0.15, 0.75),
    "openai/gpt-oss-20b": (0.075, 0.30),
}


def _cost(model: Optional[str], usage: dict) -> float:
    price_in, price_out = MODEL_PRICES.get(model or "", (0.0, 0.0))
    return (int(usage.get("prompt_tokens") or 0) * price_in + int(usage.get("completion_tokens") or 0) * price_out) / 1e6


def labelled_report(report_path: Path) -> dict:
    if not report_path.exists():
        return {
            "status": "AWAITING_PHASE_0_DATA",
            "message": "No labelled run yet. Label settled claims with the known vehicle, damaged panels, "
                       "final invoice and the lane an adjuster chose, then run "
                       "python eval/run_eval.py --golden eval/golden_set.jsonl. The report appears here.",
            "metrics": {"unsafe_fast_track_rate": None, "left_right_swap_rate": None,
                        "median_abs_pct_error": None, "lane_agreement": None},
        }
    rep = json.loads(report_path.read_text())
    s = rep["summary"]
    return {
        "status": "AVAILABLE",
        "message": f"{rep['label']}: {s['n']} photos scored, {rep['errors']} failed. Model {rep['model']}, "
                   f"prompt {rep['prompt_version']}, {rep['created_at']}.",
        "metrics": {
            "unsafe_fast_track_rate": s["routing"]["unsafe_fast_track_rate"],
            "left_right_swap_rate": s["damage"]["side_swap_rate"],
            "median_abs_pct_error": s["cost"]["median_abs_pct_error"],
            "lane_agreement": s["routing"]["lane_agreement"],
        },
    }


def usage_summary(audit_dir: Path, report_path: Path) -> dict:
    records = store.read_jsonl(audit_dir / "assessments.jsonl")
    feedback = store.read_jsonl(audit_dir / "feedback.jsonl")
    tokens_in = tokens_out = 0
    cost = 0.0
    lanes: dict = {}
    assessments = stored = 0
    for rec in records:
        meta = rec.get("meta", {})
        call = meta.get("call") or {}
        if meta.get("served_from") == "model":  # stored replays cost nothing
            usage, repair = call.get("usage") or {}, call.get("repair_usage") or {}
            tokens_in += int(usage.get("prompt_tokens") or 0) + int(repair.get("prompt_tokens") or 0)
            tokens_out += int(usage.get("completion_tokens") or 0) + int(repair.get("completion_tokens") or 0)
            cost += _cost(call.get("model"), usage) + _cost(call.get("repaired_by"), repair)
        else:
            stored += 1
        if ":stability" in meta.get("source", ""):
            continue  # consistency runs cost tokens but are not claims
        assessments += 1
        lane = rec.get("routing", {}).get("lane", "UNKNOWN")
        lanes[lane] = lanes.get(lane, 0) + 1
    wrong = sum(f.get("decision_type") == "SOMETHING_IS_WRONG" for f in feedback)
    return {
        "total_assessments": assessments,
        "stored_fallback_count": stored,
        "lane_breakdown": lanes,
        "feedback_count": len(feedback),
        "corrections_count": wrong,
        "agreement_rate": None if not feedback else round((len(feedback) - wrong) / len(feedback), 3),
        "tokens": {"prompt_tokens": tokens_in, "completion_tokens": tokens_out,
                   "estimated_cost_usd": round(cost, 5)},
        "labelled_set_report": labelled_report(report_path),
    }
