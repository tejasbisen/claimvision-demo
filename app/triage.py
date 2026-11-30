"""Routing. This is the output the claims operation acts on, so every decision
carries the rules that fired. Nothing here authorises a payment: the fastest
lane is a *candidate* that an adjuster confirms.

Order matters. The first lane whose rules fire wins, and the lanes are checked
from most to least cautious."""
from __future__ import annotations

from .schemas import VisionAssessment

RETAKE = "RETAKE_PHOTO"
FIELD = "PHYSICAL_INSPECTION"
REVIEW = "DESK_REVIEW"
FAST = "FAST_TRACK"

LANES = {
    RETAKE: "Ask for a New Photo",
    FIELD: "Send to Physical Inspection",
    REVIEW: "Desk Adjuster Review",
    FAST: "Fast-Track Candidate",
}

_FIELD_FLAGS = {
    "airbag_deployed": "Airbag deployment visible",
    "structural_crush": "Deformation appears to extend behind the outer panel",
    "wheel_or_suspension": "Wheel or suspension involvement",
    "fluid_leak": "Fluid leak visible",
    "possible_total_loss": "Damage extent suggests a possible total loss",
}


def route(vision: VisionAssessment, estimate: dict, *, fast_track_max_usd: float, review_max_components: int) -> dict:
    def result(lane: str, reasons: list[str]) -> dict:
        return {"lane": lane, "label": LANES[lane], "reasons": reasons, "human_confirmation_required": True}

    if not vision.image_usable or "not_a_vehicle" in vision.image_issues:
        issues = ", ".join(i.replace("_", " ") for i in vision.image_issues) or "model could not assess the image"
        return result(RETAKE, [f"Photo not usable: {issues}", "No repair estimate is produced from an unusable photo."])

    field = [text for flag, text in _FIELD_FLAGS.items() if flag in vision.risk_flags]
    if field:
        return result(FIELD, field + ["Risk flags override the price: someone needs to see the vehicle."])

    review: list[str] = []
    if not vision.damage_visible or not vision.components:
        review.append("No damage identified in this photo; check it matches the reported loss")
    if vision.image_issues:
        review.append("Photo quality: " + ", ".join(i.replace("_", " ") for i in vision.image_issues))
    if not vision.vehicle.make or not vision.vehicle.model:
        review.append("Make or model not identified from the photo")
    elif vision.vehicle.confidence in (None, "low"):
        review.append("Vehicle identification is low confidence")
    weak = [c.panel.replace("_", " ") for c in vision.components if c.confidence in (None, "low")]
    if weak:
        review.append("Low-confidence damage call on: " + ", ".join(weak))
    if "adas_sensor_zone" in vision.risk_flags:
        review.append("Damage in a sensor zone; calibration may be needed")
    if estimate.get("unpriced_panels"):
        review.append("Could not price: " + ", ".join(estimate["unpriced_panels"]))
    if len(vision.components) > review_max_components:
        review.append(f"{len(vision.components)} panels damaged (fast track allows up to {review_max_components})")
    high = (estimate.get("range") or {}).get("high")
    if high is not None and high > fast_track_max_usd:
        review.append(f"High scenario ${high:,.0f} is above the ${fast_track_max_usd:,.0f} fast-track limit")
    if review:
        return result(REVIEW, review)

    return result(FAST, [
        f"{len(vision.components)} damaged panel, no risk flags",
        f"High scenario ${high:,.0f} is within the ${fast_track_max_usd:,.0f} limit",
        "Vehicle and damage calls are medium or high confidence",
    ])
