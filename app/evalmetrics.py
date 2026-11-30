"""Scoring functions shared by the evaluation CLI and the in-app consistency
check. All pure functions over result dicts, so they are unit tested."""
from __future__ import annotations

import re
import statistics
from itertools import combinations
from typing import Iterable, Optional

from .triage import FAST, FIELD, REVIEW

_COLOUR_FAMILIES = {
    "white": {"white", "pearl", "ivory", "cream"},
    "black": {"black"},
    "grey": {"grey", "gray", "silver", "gunmetal", "charcoal", "graphite"},
    "blue": {"blue", "navy", "teal"},
    "red": {"red", "maroon", "burgundy"},
    "green": {"green"},
    "brown": {"brown", "beige", "tan", "bronze", "gold", "champagne"},
    "yellow": {"yellow"},
    "orange": {"orange"},
}


def _norm(value: Optional[str]) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def text_match(pred: Optional[str], truth: Optional[str]) -> Optional[bool]:
    """None when there is no label to score against."""
    if not _norm(truth):
        return None
    p, t = _norm(pred), _norm(truth)
    if not p:
        return False
    return p == t or t in p.split() or p in t.split() or p.replace(" ", "") == t.replace(" ", "")


def colour_family(value: Optional[str]) -> Optional[str]:
    words = set(_norm(value).split())
    for family, names in _COLOUR_FAMILIES.items():
        if words & names:
            return family
    return None


def colour_match(pred: Optional[str], truth: Optional[str]) -> Optional[bool]:
    if not _norm(truth):
        return None
    fp, ft = colour_family(pred), colour_family(truth)
    return fp == ft if (fp and ft) else _norm(pred) == _norm(truth)


def unsided(panel: str) -> str:
    return re.sub(r"(^|_)(left|right)(_|$)", lambda m: "_" if m.group(1) and m.group(3) else "", panel).strip("_")


def set_prf(pred: Iterable[str], truth: Iterable[str]) -> dict:
    p, t = set(pred), set(truth)
    tp = len(p & t)
    precision = tp / len(p) if p else (1.0 if not t else 0.0)
    recall = tp / len(t) if t else (1.0 if not p else 0.0)
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "exact": p == t}


def score_item(result: dict, truth: dict) -> dict:
    """Score one pipeline result against one labelled record. Every metric is
    None when the label for it is absent, so partial labels are usable."""
    pred_panels = [c["panel"] for c in result["damage"]["components"]]
    row: dict = {
        "make_ok": text_match(result["vehicle"].get("make"), truth.get("make")),
        "model_ok": text_match(result["vehicle"].get("model"), truth.get("model")),
        "colour_ok": colour_match(result["vehicle"].get("colour"), truth.get("colour")),
        "abstained_vehicle": not result["vehicle"].get("make"),
        "lane": result["routing"]["lane"],
        "estimate": result["estimate"].get("estimate"),
        "range_low": result["estimate"]["range"].get("low"),
        "range_high": result["estimate"]["range"].get("high"),
        "latency_ms": (result.get("meta", {}).get("call") or {}).get("latency_ms"),
    }
    if "panels" in truth:
        row["panels"] = set_prf(pred_panels, truth["panels"])
        row["panels_unsided"] = set_prf(map(unsided, pred_panels), map(unsided, truth["panels"]))
        # Right panel type, wrong side: the classic single-photo error.
        row["side_swap"] = row["panels_unsided"]["exact"] and not row["panels"]["exact"]
    actions = truth.get("actions") or {}
    if actions:
        pred_actions = {c["panel"]: c["recommended_action"] for c in result["damage"]["components"]}
        shared = [p for p in actions if p in pred_actions]
        row["action_agreement"] = (sum(pred_actions[p] == actions[p] for p in shared) / len(shared)) if shared else None
    actual = truth.get("final_repair_cost")
    if actual and row["estimate"] is not None:
        err = row["estimate"] - actual
        row.update({
            "actual_cost": actual,
            "signed_pct_error": err / actual,
            "abs_pct_error": abs(err) / actual,
            "in_range": (row["range_low"] is not None and row["range_low"] <= actual
                         and (row["range_high"] is None or actual <= row["range_high"])),
        })
    if truth.get("expected_lane"):
        row["expected_lane"] = truth["expected_lane"]
        row["lane_ok"] = row["lane"] == truth["expected_lane"]
        # The error that costs money: the system offers the fast lane on a claim
        # an expert would have sent for review or inspection.
        row["unsafe_fast_track"] = row["lane"] == FAST and truth["expected_lane"] in (REVIEW, FIELD)
    return row


def _rate(values: list) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return (sum(bool(v) for v in vals) / len(vals)) if vals else None


def _mean(values: list) -> Optional[float]:
    vals = [v for v in values if v is not None]
    return statistics.fmean(vals) if vals else None


def _pct(values: list, q: float) -> Optional[float]:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    return vals[min(len(vals) - 1, int(round(q * (len(vals) - 1))))]


def summarise(rows: list[dict]) -> dict:
    cost_rows = [r for r in rows if "abs_pct_error" in r]
    ape = [r["abs_pct_error"] for r in cost_rows]
    lane_rows = [r for r in rows if "lane_ok" in r]
    return {
        "n": len(rows),
        "vehicle": {
            "make_accuracy": _rate([r.get("make_ok") for r in rows]),
            "model_accuracy": _rate([r.get("model_ok") for r in rows]),
            "colour_accuracy": _rate([r.get("colour_ok") for r in rows]),
            "abstention_rate": _rate([r.get("abstained_vehicle") for r in rows]),
        },
        "damage": {
            "n": sum("panels" in r for r in rows),
            "panel_precision": _mean([r["panels"]["precision"] for r in rows if "panels" in r]),
            "panel_recall": _mean([r["panels"]["recall"] for r in rows if "panels" in r]),
            "panel_f1": _mean([r["panels"]["f1"] for r in rows if "panels" in r]),
            "panel_f1_ignoring_side": _mean([r["panels_unsided"]["f1"] for r in rows if "panels" in r]),
            "side_swap_rate": _rate([r.get("side_swap") for r in rows if "panels" in r]),
            "action_agreement": _mean([r.get("action_agreement") for r in rows]),
        },
        "cost": {
            "n": len(cost_rows),
            "median_abs_pct_error": statistics.median(ape) if ape else None,
            "mean_abs_pct_error": _mean(ape),
            "within_20pct": _rate([a <= 0.20 for a in ape]) if ape else None,
            "mean_signed_pct_error": _mean([r["signed_pct_error"] for r in cost_rows]),
            "under_estimate_rate": _rate([r["signed_pct_error"] < 0 for r in cost_rows]) if cost_rows else None,
            "actual_inside_range": _rate([r["in_range"] for r in cost_rows]) if cost_rows else None,
        },
        "routing": {
            "n": len(lane_rows),
            "lane_agreement": _rate([r["lane_ok"] for r in lane_rows]),
            "unsafe_fast_track_rate": _rate([r["unsafe_fast_track"] for r in lane_rows]),
            "fast_track_share": _rate([r["lane"] == FAST for r in rows]),
            "lane_counts": {lane: sum(r["lane"] == lane for r in rows) for lane in sorted({r["lane"] for r in rows})},
        },
        "latency_ms": {"p50": _pct([r.get("latency_ms") for r in rows], 0.5),
                       "p95": _pct([r.get("latency_ms") for r in rows], 0.95)},
    }


def stability(results: list[dict]) -> dict:
    """Agreement between repeated runs on the SAME photo. Needs no labels, so it
    can be shown live: a system that changes its answer when asked twice cannot
    be audited, whatever its accuracy."""
    n = len(results)
    ids = [(_norm(r["vehicle"].get("make")), _norm(r["vehicle"].get("model"))) for r in results]
    lanes = [r["routing"]["lane"] for r in results]
    panel_sets = [frozenset(c["panel"] for c in r["damage"]["components"]) for r in results]
    pairs = list(combinations(panel_sets, 2))
    jaccard = [(len(a & b) / len(a | b)) if (a | b) else 1.0 for a, b in pairs]
    estimates = [r["estimate"].get("estimate") for r in results if r["estimate"].get("estimate") is not None]
    spread = None
    if len(estimates) >= 2 and statistics.median(estimates) > 0:
        spread = (max(estimates) - min(estimates)) / statistics.median(estimates)
    return {
        "runs": n,
        "vehicle_id_consistent": len(set(ids)) == 1,
        "lane_consistent": len(set(lanes)) == 1,
        "lanes": lanes,
        "panel_set_agreement": statistics.fmean(jaccard) if jaccard else None,
        "estimates": estimates,
        "estimate_spread_pct": spread,
        "stable": len(set(ids)) == 1 and len(set(lanes)) == 1 and all(j == 1.0 for j in jaccard)
                  and (spread is None or spread <= 0.10),
    }
