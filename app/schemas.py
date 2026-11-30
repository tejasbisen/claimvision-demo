"""The contract between the vision model and everything downstream.

Design rule: nothing in this file invents a value. If the model does not say
something, the field is None or empty and the router treats that as a reason
for a person to look. The first version of this prototype defaulted missing
confidences to 0.88 and 0.92, which put made-up numbers on screen."""
from __future__ import annotations

import re
from typing import List, Literal, Optional

from pydantic import BaseModel, Field, field_validator

Level = Literal["low", "medium", "high"]

PANELS = (
    "front_bumper", "rear_bumper", "hood", "trunk_lid", "roof", "grille",
    "front_left_fender", "front_right_fender",
    "rear_left_quarter", "rear_right_quarter",
    "front_left_door", "front_right_door", "rear_left_door", "rear_right_door",
    "left_mirror", "right_mirror",
    "left_headlamp", "right_headlamp", "left_taillamp", "right_taillamp",
    "windshield", "rear_glass", "side_glass", "wheel_tire", "other",
)
DAMAGE_TYPES = ("scratch", "dent", "crease", "crack_tear", "crush", "shattered", "missing")
ACTIONS = ("pdr_or_buff", "repair_refinish", "replace_refinish")
RISK_FLAGS = (
    "airbag_deployed", "structural_crush", "wheel_or_suspension",
    "fluid_leak", "adas_sensor_zone", "possible_total_loss",
)
IMAGE_ISSUES = (
    "not_a_vehicle", "blurry", "too_dark", "glare", "too_far", "too_close",
    "damage_partly_out_of_frame", "multiple_vehicles", "screenshot_or_photo_of_screen",
)

_ALIASES = {
    "bonnet": "hood", "boot": "trunk_lid", "boot_lid": "trunk_lid", "tailgate": "trunk_lid",
    "liftgate": "trunk_lid", "bumper_front": "front_bumper", "bumper_rear": "rear_bumper",
    "left_front_fender": "front_left_fender", "right_front_fender": "front_right_fender",
    "left_rear_quarter": "rear_left_quarter", "right_rear_quarter": "rear_right_quarter",
    "left_rear_quarter_panel": "rear_left_quarter", "right_rear_quarter_panel": "rear_right_quarter",
    "rear_left_quarter_panel": "rear_left_quarter", "rear_right_quarter_panel": "rear_right_quarter",
    "left_front_door": "front_left_door", "right_front_door": "front_right_door",
    "left_rear_door": "rear_left_door", "right_rear_door": "rear_right_door",
    "wheel": "wheel_tire", "tire": "wheel_tire", "tyre": "wheel_tire",
    "rear_windshield": "rear_glass", "back_glass": "rear_glass",
    "pdr_buff": "pdr_or_buff", "pdr": "pdr_or_buff", "buff": "pdr_or_buff",
    "repair": "repair_refinish", "replace": "replace_refinish",
    "crush_structural": "crush", "crack": "crack_tear", "tear": "crack_tear",
}


def _slug(value: object) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(value).strip().lower()).strip("_")
    return _ALIASES.get(s, s)


def _blank_to_none(value: object) -> object:
    if value is None:
        return None
    if isinstance(value, str) and value.strip().lower() in {"", "unknown", "n/a", "na", "none", "null", "unclear"}:
        return None
    return value


class Component(BaseModel):
    panel: str
    panel_raw: Optional[str] = None  # what the model wrote when it was not on the list
    damage_type: Literal[DAMAGE_TYPES]  # type: ignore[valid-type]
    severity: Literal["minor", "moderate", "severe"]
    recommended_action: Literal[ACTIONS]  # type: ignore[valid-type]
    confidence: Optional[Level] = None
    box_2d: Optional[List[int]] = Field(
        default=None, description="[ymin, xmin, ymax, xmax] on a 0-1000 scale; None if not given"
    )
    evidence: Optional[str] = None

    @field_validator("damage_type", "recommended_action", "severity", mode="before")
    @classmethod
    def _norm(cls, v: object) -> str:
        return _slug(v)

    @field_validator("confidence", mode="before")
    @classmethod
    def _conf(cls, v: object) -> object:
        v = _blank_to_none(v)
        return _slug(v) if v is not None else None

    @field_validator("box_2d", mode="before")
    @classmethod
    def _box(cls, v: object) -> object:
        # A malformed box is dropped, never replaced with a made-up one.
        try:
            box = [int(round(float(x))) for x in v]  # type: ignore[union-attr]
        except Exception:
            return None
        if len(box) != 4 or any(x < 0 or x > 1000 for x in box):
            return None
        ymin, xmin, ymax, xmax = box
        if ymax <= ymin or xmax <= xmin:
            return None
        return box

    def model_post_init(self, _ctx: object) -> None:
        slug = _slug(self.panel)
        if slug not in PANELS:
            self.panel_raw = self.panel_raw or str(self.panel)
            slug = "other"
        self.panel = slug


class Vehicle(BaseModel):
    make: Optional[str] = None
    model: Optional[str] = None
    colour: Optional[str] = None
    year_range: Optional[str] = None
    body_type: Optional[str] = None
    confidence: Optional[Level] = None
    basis: Optional[str] = Field(default=None, description="What in the photo supports the ID: badge, grille shape...")

    @field_validator("make", "model", "colour", "year_range", "body_type", "basis", mode="before")
    @classmethod
    def _none(cls, v: object) -> object:
        v = _blank_to_none(v)
        return str(v).strip() if v is not None else None

    @field_validator("confidence", mode="before")
    @classmethod
    def _conf(cls, v: object) -> object:
        v = _blank_to_none(v)
        return _slug(v) if v is not None else None


class VisionAssessment(BaseModel):
    """What the model is allowed to say. No prices: the model describes, code prices."""

    image_usable: bool
    image_issues: List[str] = Field(default_factory=list)
    vehicle: Vehicle = Field(default_factory=Vehicle)
    damage_visible: bool
    damage_summary: str = ""
    components: List[Component] = Field(default_factory=list)
    risk_flags: List[str] = Field(default_factory=list)
    not_assessable: List[str] = Field(
        default_factory=list, description="Things a single exterior photo cannot establish"
    )

    @field_validator("image_issues", "risk_flags", mode="before")
    @classmethod
    def _slugs(cls, v: object) -> list:
        return [_slug(x) for x in (v or [])]  # type: ignore[union-attr]

    @field_validator("vehicle", mode="before")
    @classmethod
    def _veh(cls, v: object) -> object:
        return v or {}
