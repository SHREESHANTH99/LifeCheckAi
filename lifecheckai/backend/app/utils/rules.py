# ─────────────────────────────────────────
# AIR QUALITY RULES
# ─────────────────────────────────────────

from math import asin, cos, isnan, radians, sin, sqrt


def haversine_km(lat: float, lon: float, other_lat: float, other_lon: float) -> float:
    lat, lon, other_lat, other_lon = map(radians, (lat, lon, other_lat, other_lon))
    distance = sin((other_lat - lat) / 2) ** 2 + cos(lat) * cos(other_lat) * sin((other_lon - lon) / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(min(1.0, distance)))


def air_safety(aqi: int | None) -> dict:
    if aqi is None:
        return {"level": "Unknown", "safe": None, "advice": "Data unavailable"}

    if aqi <= 50:
        return {
            "level": "Good",
            "safe": True,
            "advice": "Air quality is good. Safe to go outside."
        }
    elif aqi <= 100:
        return {
            "level": "Satisfactory",
            "safe": True,
            "advice": "Air quality is acceptable. Sensitive groups should limit prolonged outdoor activity."
        }
    elif aqi <= 200:
        return {
            "level": "Moderately Polluted",
            "safe": False,
            "advice": "Sensitive groups should reduce prolonged outdoor activity."
        }
    elif aqi <= 300:
        return {
            "level": "Poor",
            "safe": False,
            "advice": "Limit prolonged outdoor activity."
        }
    elif aqi <= 400:
        return {
            "level": "Very Poor",
            "safe": False,
            "advice": "Avoid prolonged outdoor activity."
        }
    else:
        return {
            "level": "Severe",
            "safe": False,
            "advice": "Avoid outdoor exertion."
        }


def aqi_safety_score(aqi: int | float) -> float:
    points = ((0, 100), (50, 90), (100, 75), (200, 45), (300, 25), (400, 15), (500, 0))
    aqi = max(0, min(aqi, 500))
    for (lower, upper_score), (upper, lower_score) in zip(points, points[1:]):
        if aqi <= upper:
            return upper_score + (lower_score - upper_score) * (aqi - lower) / (upper - lower)
    return 0.0


# ─────────────────────────────────────────
# WEATHER RULES
# ─────────────────────────────────────────

def weather_safety(temp: float | None, condition: str = "") -> dict:
    condition_lower = condition.lower()

    # Condition-based checks
    if any(word in condition_lower for word in ["thunderstorm", "tornado", "hurricane"]):
        return {
            "level": "Dangerous",
            "safe": False,
            "advice": "Severe weather detected. Stay indoors. Avoid travel."
        }

    if "heavy rain" in condition_lower or "flood" in condition_lower:
        return {
            "level": "High Risk",
            "safe": False,
            "advice": "Heavy rain/flood risk. Avoid low-lying areas and travel."
        }

    if temp is None:
        return {"level": "Unknown", "safe": None, "advice": "Weather data unavailable"}

    # Temperature-based checks
    if temp >= 45:
        return {
            "level": "Extreme Heat",
            "safe": False,
            "advice": "Extreme heatwave. Stay indoors. Drink water. Avoid outdoor work."
        }
    elif temp >= 40:
        return {
            "level": "Heat Risk",
            "safe": False,
            "advice": "Very hot. Limit outdoor activity. Stay hydrated. Wear light clothing."
        }
    elif temp <= 0:
        return {
            "level": "Freezing",
            "safe": False,
            "advice": "Freezing temperatures. Risk of frostbite. Wear layers."
        }
    elif temp <= 5:
        return {
            "level": "Cold Risk",
            "safe": False,
            "advice": "Very cold. Wear warm clothing. Vulnerable groups stay indoors."
        }
    else:
        return {
            "level": "Normal",
            "safe": True,
            "advice": "Weather conditions are normal. Safe to go outside."
        }


# ─────────────────────────────────────────
# POLLEN RULES
# ─────────────────────────────────────────

def pollen_safety(pollen_data: dict | None) -> dict:
    available = {}
    missing = []
    for pollen_type, report in (pollen_data or {}).items():
        value = report.get("level") if isinstance(report, dict) else None
        if isinstance(value, (int, float)) and 0 <= value <= 5:
            available[pollen_type] = value
        else:
            missing.append(pollen_type)
    if not available:
        return {"level": "Unknown", "advice": "Pollen levels were not reported.", "missing_types": missing}

    worst_type = max(available, key=available.__getitem__)
    value = available[worst_type]
    level = "None" if value == 0 else "Low" if value <= 2 else "Moderate" if value <= 3 else "High" if value <= 4 else "Very High"
    advice = "Reported pollen types are at zero." if value == 0 else f"{level} {worst_type} pollen in the provider forecast."
    if missing:
        advice += " Some pollen types were not reported."
    return {"level": level, "advice": advice, "missing_types": missing}

    # Find highest pollen level
    max_level = 0
    worst_type = "Unknown"

    for ptype, info in pollen_data.items():
        level = info.get("level") or 0
        if level > max_level:
            max_level = level
            worst_type = ptype

    if max_level == 0:
        return {"level": "None", "advice": "No significant pollen. Safe for allergy sufferers."}
    elif max_level <= 2:
        return {"level": "Low", "advice": f"Low {worst_type} pollen. Allergy sufferers can go out with minimal precaution."}
    elif max_level <= 3:
        return {"level": "Moderate", "advice": f"Moderate {worst_type} pollen. Take antihistamines before going out."}
    elif max_level <= 4:
        return {"level": "High", "advice": f"High {worst_type} pollen. Allergy sufferers should limit outdoor time."}
    else:
        return {"level": "Very High", "advice": f"Very high {worst_type} pollen. Stay indoors if allergic."}


# ─────────────────────────────────────────
# OVERALL SAFETY SCORE
# ─────────────────────────────────────────

def overall_safety(air: dict, weather: dict, pollen: dict) -> dict:
    """
    Combines all checks into one final safety verdict.
    """
    all_safe = [
        air.get("safe"),
        weather.get("safe")
    ]

    if all(value is None for value in all_safe) and pollen.get("level") in {None, "Unknown"}:
        return {"verdict": "UNKNOWN", "color": "yellow", "summary": "Outdoor readings are unavailable."}

    if any(s is False for s in all_safe):
        return {
            "verdict": "UNSAFE",
            "color": "red",
            "summary": "One or more conditions make it unsafe to go outside."
        }
    elif pollen.get("level") in {"High", "Very High"}:
        return {
            "verdict": "CAUTION",
            "color": "yellow",
            "summary": "Elevated pollen may affect outdoor activities for allergy sufferers."
        }
    elif all(s is True for s in all_safe):
        return {
            "verdict": "SAFE",
            "color": "green",
            "summary": "Available air and weather readings show no elevated outdoor risk."
        }
    return {
        "verdict": "CAUTION",
        "color": "yellow",
        "summary": "Exercise caution. Check individual alerts."
    }


def evaluate_bis_is10500(params: dict) -> dict:
    limits = {
        "fecal_coliform": (None, 0),
        "total_coliform": (None, 0),
        "arsenic": (None, 0.01),
        "fluoride": (None, 1.5),
        "nitrate": (None, 45),
        "ph": (6.5, 8.5),
        "tds": (None, 2000),
        "bod": (None, 5),
        "conductivity": (None, 3000),
    }
    critical = {"fecal_coliform", "total_coliform", "arsenic", "fluoride", "nitrate", "ph", "tds"}
    violations: list[str] = []
    untested: list[str] = []

    for name, (lower, upper) in limits.items():
        try:
            value = float(params.get(name))
        except (TypeError, ValueError):
            value = float("nan")

        if isnan(value):
            if name in critical:
                untested.append(name)
        elif value > upper or (lower is not None and value < lower):
            violations.append(name)

    status = "drinkable"
    if violations:
        status = "not_drinkable"
    elif untested:
        status = "unverified"

    return {
        "drinkable": status == "drinkable",
        "status": status,
        "violations": violations,
        "untested_critical_params": untested,
        "standard": "BIS IS 10500:2012",
    }
