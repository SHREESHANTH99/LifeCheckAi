from collections.abc import Mapping
from math import isfinite
from typing import Literal

from ..models.domestic_water import (
    Parameter, TreatmentRecommendation, Unit, UseCaseAssessment, UseCaseAssessments,
)

Readings = Mapping[str, float | None]
UNIT: dict[Parameter, Unit] = {
    "ph": "pH", "tds": "mg/L", "hardness": "mg/L as CaCO3", "chloride": "mg/L",
    "sulphate": "mg/L", "alkalinity": "mg/L as CaCO3", "iron": "mg/L",
    "arsenic": "mg/L", "uranium_raw_ug_l": "µg/L", "magnesium": "mg/L", "nitrate": "mg/L",
    "fluoride": "mg/L", "e_coli": "MPN/100 mL", "total_coliform": "MPN/100 mL",
}
URANIUM_NOTE = "CGWB source scale: µg/L, inferred from the export. Confirm the unit with the laboratory."
LIMITS: dict[Parameter, tuple[float, float]] = {
    "tds": (500, 2000), "hardness": (200, 600), "chloride": (250, 1000),
    "sulphate": (200, 400), "alkalinity": (200, 600), "iron": (1, 1),
    "arsenic": (0.01, 0.01), "uranium_raw_ug_l": (30, 30),
    "magnesium": (30, 100), "nitrate": (45, 45), "fluoride": (1, 1.5),
    "e_coli": (0, 0), "total_coliform": (0, 0),
}
HardnessBand = Literal["Soft", "Moderately Hard", "Hard", "Very Hard", "Severely Hard"]


def reading(values: Readings, name: Parameter) -> float | None:
    value = values.get(name)
    return value if value is not None and isfinite(value) and (value >= 0 or name == "ph") else None


def above(values: Readings, name: Parameter, limit: float) -> bool:
    value = reading(values, name)
    return value is not None and value > limit


def outside_ph(values: Readings) -> bool:
    ph = reading(values, "ph")
    return ph is not None and not 6.5 <= ph <= 8.5


def drinking(values: Readings) -> UseCaseAssessment:
    breached: list[Parameter] = ["ph"] if outside_ph(values) else []
    borderline: list[Parameter] = []
    notes = ["Permissible limits apply only when an alternative source is unavailable."]
    for name, (acceptable, permissible) in LIMITS.items():
        if name == "sulphate" and above(values, name, acceptable):
            magnesium = reading(values, "magnesium")
            if magnesium is None:
                notes.append("The sulphate allowance up to 400 mg/L requires magnesium at or below 30 mg/L. Magnesium is untested.")
            elif magnesium > 30:
                permissible = acceptable
        if above(values, name, permissible):
            breached.append(name)
        elif above(values, name, acceptable):
            borderline.append(name)

    missing = [
        label for name, label in (
            ("nitrate", "Nitrate (absent in CGWB export)"),
            ("fluoride", "Fluoride (absent in CGWB export)"),
            ("ph", "pH"), ("tds", "TDS"), ("arsenic", "Arsenic"), ("uranium_raw_ug_l", "Uranium"),
        )
        if reading(values, name) is None
    ]
    if any(reading(values, name) is None for name in ("e_coli", "total_coliform")):
        missing.append("E. coli / Total Coliform (not tested in CGWB groundwater)")
    if reading(values, "uranium_raw_ug_l") is not None:
        notes.append(URANIUM_NOTE)
    if above(values, "iron", 0.3):
        notes.append("Iron above 0.3 mg/L may cause staining before the 1.0 mg/L drinking limit is reached.")

    if breached:
        status = "exceeds_limits"
    elif "sulphate" in borderline and reading(values, "magnesium") is None:
        status = "insufficient_data"
    elif borderline:
        status = "permissible_only"
    elif any(reading(values, name) is None for name in ("ph", "tds")):
        status = "insufficient_data"
    else:
        status = "meets_tested_limits"
    return UseCaseAssessment(
        status=status, effects=notes, breached_params=breached,
        borderline_params=borderline, untested_critical_params=missing,
    )


def hardness_band(hardness: float | None) -> HardnessBand | None:
    if hardness is None:
        return None
    if hardness < 60:
        return "Soft"
    if hardness < 120:
        return "Moderately Hard"
    if hardness < 180:
        return "Hard"
    if hardness <= 300:
        return "Very Hard"
    return "Severely Hard"


def household_assessment(
    values: Readings, required: tuple[Parameter, ...], effects: list[str], *, high: bool = False,
) -> UseCaseAssessment:
    status = "high" if high else "moderate" if effects else (
        "insufficient_data" if any(reading(values, item) is None for item in required) else "low"
    )
    return UseCaseAssessment(
        status=status, effects=effects, hardness_band=hardness_band(reading(values, "hardness")),
    )


def bathing(values: Readings) -> UseCaseAssessment:
    effects = []
    if above(values, "hardness", 180) or outside_ph(values):
        effects.append("Soap scum, reduced shampoo lather, a dry or tight skin feel, and coarser-feeling hair are possible.")
    if above(values, "iron", 0.3):
        effects.append("Iron may leave a stained film and a metallic odor.")
    return household_assessment(values, ("hardness", "ph", "iron"), effects, high=above(values, "hardness", 300))


def laundry(values: Readings) -> UseCaseAssessment:
    effects = []
    if above(values, "iron", 1):
        effects.append("Severe rust staining is possible, especially on whites.")
    elif above(values, "iron", 0.3):
        effects.append("Moderate yellow or orange staining is possible on whites.")
    if above(values, "hardness", 180):
        effects.append("Hard water can reduce detergent lather and leave fabrics stiff or dull.")
    if above(values, "tds", 1000):
        effects.append("Chalky mineral residue can be visible on dark fabrics.")
    return household_assessment(values, ("hardness", "iron", "tds"), effects, high=above(values, "iron", 1))


def appliances(values: Readings) -> UseCaseAssessment:
    effects = []
    if above(values, "hardness", 600):
        effects.append("Rapid, severe limescale buildup can affect geyser coils, showerheads, and washing-machine drums.")
    elif above(values, "hardness", 300):
        effects.append("Severe limescale buildup can affect geyser coils, showerheads, and washing-machine drums.")
    elif above(values, "hardness", 200):
        effects.append("Limescale can build up on geyser coils, showerheads, and washing-machine drums.")
    chloride_risk = above(values, "chloride", 250)
    ph = reading(values, "ph")
    acid_chloride = chloride_risk and ph is not None and ph < 7.0
    if acid_chloride:
        effects.append("Elevated chloride combined with pH below 7 increases pipe and drum corrosion risk.")
    elif chloride_risk:
        effects.append("Elevated chloride can increase pipe and drum corrosion risk.")
    return household_assessment(
        values, ("hardness", "chloride", "ph"), effects, high=above(values, "hardness", 300) or acid_chloride,
    )


def assess_use_cases(values: Readings) -> UseCaseAssessments:
    return UseCaseAssessments(
        drinking=drinking(values), bathing=bathing(values), laundry=laundry(values), appliances=appliances(values),
    )


def recommended_treatment(values: Readings) -> list[TreatmentRecommendation]:
    options: list[TreatmentRecommendation] = []
    ro_triggers = [
        f"{label} {reading(values, name):.8g} {UNIT[name]} exceeds {limit:g} {UNIT[name]}"
        for name, label, limit in (("tds", "TDS", 500), ("arsenic", "Arsenic", 0.01), ("uranium_raw_ug_l", "Uranium", 30))
        if above(values, name, limit)
    ]
    if ro_triggers:
        options.append(TreatmentRecommendation(
            priority=1, treatment="RO Purifier", reason=". ".join(ro_triggers) + ".",
            note="Confirm the household sample and select a system validated for the specific contaminants. Test treated water.",
        ))
    else:
        microbial = [reading(values, name) for name in ("e_coli", "total_coliform")]
        if any(value is not None and value > 0 for value in microbial):
            detections = [
                f"{name} {value:g} MPN/100 mL"
                for name, value in zip(("E. coli", "total coliform"), microbial)
                if value is not None and value > 0
            ]
            reason = "Positive microbial readings included " + ", ".join(detections) + "."
        elif None in microbial:
            reason = "E. coli or total coliform is untested in the supplied readings."
        else:
            reason = "Reported E. coli and total coliform were zero. A microbial barrier may still be considered."
        options.append(TreatmentRecommendation(
            priority=1, treatment="UV + UF Purifier", reason=reason,
            note="A microbial barrier depends on correct installation, maintenance, and water clarity. Test the household water for chemical and microbial quality.",
        ))
    iron = reading(values, "iron")
    if iron is not None and iron > 0.3:
        options.append(TreatmentRecommendation(
            priority=len(options) + 1, treatment="Iron Removal Filter",
            reason=f"Iron {iron:.8g} mg/L exceeds the 0.3 mg/L staining threshold.",
        ))
    hardness = reading(values, "hardness")
    if hardness is not None and hardness > 200:
        options.append(TreatmentRecommendation(
            priority=len(options) + 1, treatment="Whole-House Water Softener",
            reason=f"Hardness {hardness:.8g} mg/L as CaCO3 exceeds the 200 mg/L scaling threshold.",
        ))
    if hardness is not None and 150 <= hardness <= 300:
        options.append(TreatmentRecommendation(
            priority=len(options) + 1, treatment="Inline Shower/Tap Hardness Filter",
            reason=f"Hardness {hardness:.8g} mg/L as CaCO3 is within the 150–300 mg/L point-of-use treatment band.",
            note="A rental or budget option. Choose a device rated for reducing dissolved hardness.",
        ))
    return options
