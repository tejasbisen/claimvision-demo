"""Hand-written model outputs used by the tests and by the UI screenshots.
They are test inputs, not results from a real model."""

MINOR = {
    "image_usable": True, "image_issues": [],
    "vehicle": {"make": "Toyota", "model": "Camry", "colour": "Silver", "year_range": "2018-2020",
                "body_type": "sedan", "confidence": "high", "basis": "Toyota badge and CAMRY lettering on trunk lid"},
    "damage_visible": True,
    "damage_summary": "Rear bumper dent with scratching on the left side",
    "components": [{"panel": "rear_bumper", "damage_type": "dent", "severity": "minor",
                    "recommended_action": "repair_refinish", "confidence": "high",
                    "box_2d": [520, 120, 760, 480], "evidence": "Shallow dent with paint scuffs, no cracking"}],
    "risk_flags": [], "not_assessable": ["bumper reinforcement bar behind the cover"],
}

SEVERE = {
    "image_usable": True, "image_issues": [],
    "vehicle": {"make": "BMW", "model": "3 Series", "colour": "Black", "year_range": "2019-2022",
                "body_type": "sedan", "confidence": "medium", "basis": "Kidney grille shape"},
    "damage_visible": True,
    "damage_summary": "Heavy front-end impact with crushed bumper, buckled hood and broken left headlamp",
    "components": [
        {"panel": "front_bumper", "damage_type": "crush", "severity": "severe", "recommended_action": "replace_refinish",
         "confidence": "high", "box_2d": [500, 100, 850, 900], "evidence": "Bumper cover torn and pushed in"},
        {"panel": "hood", "damage_type": "crease", "severity": "severe", "recommended_action": "replace_refinish",
         "confidence": "high", "box_2d": [300, 150, 520, 850], "evidence": "Hood buckled upward"},
        {"panel": "left_headlamp", "damage_type": "shattered", "severity": "severe", "recommended_action": "replace_refinish",
         "confidence": "medium", "box_2d": [430, 640, 540, 860], "evidence": "Lens broken"},
    ],
    "risk_flags": ["structural_crush", "adas_sensor_zone"],
    "not_assessable": ["radiator support", "frame rails", "airbag system"],
}

NOT_A_CAR = {
    "image_usable": False, "image_issues": ["not_a_vehicle"], "vehicle": None,
    "damage_visible": False, "damage_summary": "", "components": [], "risk_flags": [], "not_assessable": [],
}

UNKNOWN_VEHICLE = {
    "image_usable": True, "image_issues": ["too_close"],
    "vehicle": {"make": "unknown", "model": None, "colour": "Blue", "confidence": "low", "basis": "No badge visible"},
    "damage_visible": True, "damage_summary": "Door scratch",
    "components": [{"panel": "Front Left Door", "damage_type": "scratch", "severity": "minor",
                    "recommended_action": "pdr_buff", "confidence": "medium", "box_2d": [10, 10, 5, 5]}],
    "risk_flags": [], "not_assessable": [],
}
