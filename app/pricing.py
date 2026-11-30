"""Deterministic pricing. The model describes damage; this module turns the
description into dollars from a rate card, so every figure can be traced to a
row and re-run with the same answer.

`PricingProvider` is the seam where a carrier's estimating platform plugs in.
The prototype provider reads data/rate_card.json, whose values are placeholders.
"""
from __future__ import annotations

import json
import math
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Optional

from .config import ROOT
from .schemas import Component, VisionAssessment

_LESS = {"replace_refinish": "repair_refinish", "repair_refinish": "pdr_or_buff", "pdr_or_buff": "pdr_or_buff"}
_MORE = {"pdr_or_buff": "repair_refinish", "repair_refinish": "replace_refinish", "replace_refinish": "replace_refinish"}
_SEVERITY_HOURS = {"minor": 0.75, "moderate": 1.0, "severe": 1.35}
PDR_HOURS = 1.5


class PricingProvider(ABC):
    @abstractmethod
    def estimate(self, vision: VisionAssessment, region: str = "default") -> dict: ...


class RateCardProvider(PricingProvider):
    def __init__(self, path: Optional[Path] = None):
        self.card = json.loads((path or ROOT / "data" / "rate_card.json").read_text())
        self.version = self.card["version"]

    # -- lookups ---------------------------------------------------------
    def tier_for(self, make: Optional[str]) -> tuple[str, float, bool]:
        """Returns (tier, parts multiplier, matched). An unrecognised make is
        priced at the default tier and reported as an assumption."""
        key = (make or "").strip().lower()
        for tier, spec in self.card["make_tiers"].items():
            if key and key in spec["makes"]:
                return tier, spec["parts_multiplier"], True
        tier = self.card["unknown_make_tier"]
        return tier, self.card["make_tiers"][tier]["parts_multiplier"], False

    def _line(self, comp: Component, action: str, mult: float, rates: dict) -> Optional[dict]:
        row = self.card["panels"].get(comp.panel)
        if row is None:
            return None
        # A part with no repair time (lamp, glass) can only be replaced.
        if action != "replace_refinish" and row["repair_hrs"] == 0:
            action = "replace_refinish"
        if action == "replace_refinish":
            parts, body, paint = row["part"] * mult, row["replace_hrs"], row["paint_hrs"]
        elif action == "repair_refinish":
            parts, body, paint = 0.0, row["repair_hrs"] * _SEVERITY_HOURS[comp.severity], row["paint_hrs"]
        else:
            parts, body, paint = 0.0, PDR_HOURS, 0.0
        body_cost = body * rates["body_rate"]
        paint_cost = paint * (rates["paint_rate"] + rates["paint_materials_rate"])
        return {
            "panel": comp.panel,
            "action": action,
            "parts": round(parts, 2),
            "body_hours": round(body, 1),
            "paint_hours": round(paint, 1),
            "body_cost": round(body_cost, 2),
            "paint_cost": round(paint_cost, 2),
            "total": round(parts + body_cost + paint_cost, 2),
        }

    # -- estimate --------------------------------------------------------
    def estimate(self, vision: VisionAssessment, region: str = "default") -> dict:
        rates = self.card["regions"].get(region) or self.card["regions"]["default"]
        tier, mult, tier_matched = self.tier_for(vision.vehicle.make)
        assumptions: list[str] = []
        if not tier_matched:
            assumptions.append(
                f"Make {'not identified' if not vision.vehicle.make else repr(vision.vehicle.make) + ' not in rate card'}; "
                f"parts priced at the {tier} tier."
            )

        lines, unpriced = [], []
        low = high = 0.0
        for comp in vision.components:
            point = self._line(comp, comp.recommended_action, mult, rates)
            if point is None:
                unpriced.append(comp.panel_raw or comp.panel)
                continue
            # Severe damage is never priced down a step: buffing out a crushed panel is not a scenario.
            less = comp.recommended_action if comp.severity == "severe" else _LESS[comp.recommended_action]
            lo = self._line(comp, less, mult, rates)
            hi = self._line(comp, _MORE[comp.recommended_action], mult, rates)
            point["severity"], point["damage_type"] = comp.severity, comp.damage_type
            lines.append(point)
            low += min(lo["total"], point["total"])
            high += max(hi["total"], point["total"])

        total = round(sum(l["total"] for l in lines), 2)
        calibration = 0.0
        if "adas_sensor_zone" in vision.risk_flags and lines:
            calibration = float(self.card["calibration_allowance"])
            high += calibration
            assumptions.append(
                f"Sensor zone affected: high scenario includes a ${calibration:,.0f} scan and calibration allowance."
            )
        if unpriced:
            assumptions.append("Not priced (no rate card row): " + ", ".join(unpriced) + ".")

        # A photo cannot bound hidden damage. When those flags are set we say so
        # instead of printing an upper figure that looks like a ceiling.
        open_ended = bool({"structural_crush", "airbag_deployed", "wheel_or_suspension", "possible_total_loss"} & set(vision.risk_flags))

        return {
            "provider": "prototype rate card",
            "rate_card_version": self.version,
            "currency": "USD",
            "region": region,
            "rates": rates,
            "vehicle_tier": tier,
            "parts_multiplier": mult,
            "line_items": lines,
            "unpriced_panels": unpriced,
            "parts_total": round(sum(l["parts"] for l in lines), 2),
            "body_total": round(sum(l["body_cost"] for l in lines), 2),
            "paint_total": round(sum(l["paint_cost"] for l in lines), 2),
            "estimate": total if lines else None,
            "range": {
                "low": math.floor(low / 10) * 10 if lines else None,
                "high": None if (open_ended or not lines) else math.ceil(high / 10) * 10,
                "high_is_open": open_ended,
                "basis": "Scenario range: each panel priced one step less and one step more invasive "
                         "than the recommended action. It is not a statistical confidence interval; "
                         "that needs settled-claim data.",
            },
            "calibration_allowance": calibration,
            "assumptions": assumptions,
            "excluded": [
                "hidden or structural damage", "paint blending onto adjacent panels",
                "mechanical and electrical", "rental, towing and storage", "tax",
            ],
        }
