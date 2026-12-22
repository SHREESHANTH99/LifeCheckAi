from datetime import datetime, timedelta, timezone
from functools import lru_cache
from math import cos, isfinite, pi, radians, sin
from pathlib import Path
from time import monotonic

import httpx

from lifecheckai.backend.app.utils.rules import air_safety, aqi_safety_score, haversine_km, weather_safety

WEATHER_URL = "https://api.open-meteo.com/v1/forecast"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
BIAS_MODEL_PATH = Path(__file__).resolve().parents[2] / "models" / "aqi_bias_model.joblib"
CACHE_TTL_SECONDS = 300
INDIA_LAT_BOUNDS = (6.0, 38.0)
INDIA_LON_BOUNDS = (68.0, 98.0)
CURRENT_WEATHER_FIELDS = (
    "temperature_2m", "relative_humidity_2m", "apparent_temperature", "weather_code",
    "wind_speed_10m", "wind_direction_10m", "uv_index",
)
WEATHER_FIELDS = (
    *CURRENT_WEATHER_FIELDS, "boundary_layer_height", "surface_pressure",
)
POLLUTANT_AIR_FIELDS = (
    "pm2_5", "pm10", "nitrogen_dioxide", "ozone", "sulphur_dioxide", "carbon_monoxide", "dust",
)
AIR_FIELDS = (
    *POLLUTANT_AIR_FIELDS, "aerosol_optical_depth",
)
PM_BREAKPOINTS = {
    "pm2_5": ((0, 30), (31, 60), (61, 90), (91, 120), (121, 250)),
    "pm10": ((0, 50), (51, 100), (101, 250), (251, 350), (351, 430)),
}
AQI_BANDS = ((0, 50), (51, 100), (101, 200), (201, 300), (301, 400))
WEATHER_CODES = {
    0: "Clear sky", 1: "Mainly clear", 2: "Partly cloudy", 3: "Overcast",
    45: "Fog", 48: "Rime fog",
    51: "Light drizzle", 53: "Drizzle", 55: "Heavy drizzle",
    56: "Freezing drizzle", 57: "Heavy freezing drizzle",
    61: "Light rain", 63: "Rain", 65: "Heavy rain",
    66: "Freezing rain", 67: "Heavy freezing rain",
    71: "Light snow", 73: "Snow", 75: "Heavy snow", 77: "Snow grains",
    80: "Light rain showers", 81: "Rain showers", 82: "Heavy rain showers",
    85: "Snow showers", 86: "Heavy snow showers",
    95: "Thunderstorm", 96: "Thunderstorm with hail", 99: "Thunderstorm with heavy hail",
}


def pm_to_naqi(concentration: float | None, pollutant: str = "pm2_5") -> int | None:
    if not isinstance(concentration, (int, float)) or not isfinite(concentration) or concentration < 0:
        return None

    breakpoints = PM_BREAKPOINTS[pollutant]
    for (low, high), (index_low, index_high) in zip(breakpoints, AQI_BANDS):
        if concentration <= high:
            fraction = (max(concentration, low) - low) / (high - low)
            return round(index_low + fraction * (index_high - index_low))

    low, high = breakpoints[-1]
    return min(500, max(401, round(400 + (concentration - high) * 100 / (high - low))))


def particulate_air_quality(pollutants: dict, source: str) -> dict | None:
    sub_indices = {
        name: pm_to_naqi(pollutants.get(name), name)
        for name in PM_BREAKPOINTS
    }
    available = {name: index for name, index in sub_indices.items() if index is not None}
    if not available:
        return None

    dominant = max(available, key=available.__getitem__)
    aqi = available[dominant]
    return {
        "aqi": aqi,
        "category": air_safety(aqi)["level"],
        "dominant_pollutant": "pm25" if dominant == "pm2_5" else dominant,
        "pollutants": {
            "pm25" if name == "pm2_5" else name: {"value": value, "units": "µg/m³"}
            for name, value in pollutants.items()
            if value is not None
        },
        "source": source,
        "aqi_basis": "particulate_estimate",
    }


@lru_cache(maxsize=256)
def _fetch(url: str, lat: float, lon: float, _cache_interval: int) -> dict:
    fields = WEATHER_FIELDS if url == WEATHER_URL else AIR_FIELDS
    current_fields = CURRENT_WEATHER_FIELDS + ("is_day",) if url == WEATHER_URL else AIR_FIELDS
    response = httpx.get(
        url,
        params={
            "latitude": lat, "longitude": lon, "timezone": "auto", "forecast_hours": 48,
            "current": ",".join(current_fields), "hourly": ",".join(fields),
        },
        timeout=10.0,
    )
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict) or not payload.get("hourly", {}).get("time"):
        raise ValueError("Missing Open-Meteo hourly data")
    payload["_fetched_at"] = datetime.now(timezone.utc).isoformat()
    return payload


def _load(url: str, lat: float, lon: float) -> dict | None:
    args = (url, round(lat, 3), round(lon, 3), int(monotonic() // CACHE_TTL_SECONDS))
    try:
        return _fetch(*args)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code not in (502, 503, 504):
            return None
    except (httpx.ConnectError, httpx.TimeoutException, httpx.RemoteProtocolError):
        pass
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return None

    try:
        return _fetch(*args)
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return None


def _hourly_rows(payload: dict, fields: tuple[str, ...]) -> dict[str, dict]:
    hourly = payload["hourly"]
    return {
        timestamp: {
            field: hourly[field][index] if index < len(hourly.get(field) or []) else None
            for field in fields
        }
        for index, timestamp in enumerate(hourly["time"])
    }


def _model_timestamp(payload: dict, current: dict) -> str | None:
    value = current.get("time")
    offset = payload.get("utc_offset_seconds")
    if not isinstance(value, str) or not isinstance(offset, int):
        return None
    try:
        local = datetime.fromisoformat(value)
        return (local if local.tzinfo else local.replace(tzinfo=timezone(timedelta(seconds=offset)))).isoformat()
    except ValueError:
        return None


def get_open_meteo_weather(lat: float, lon: float) -> dict | None:
    payload = _load(WEATHER_URL, lat, lon)
    if payload is None:
        payload = _current(WEATHER_URL, {
            "latitude": lat, "longitude": lon, "current": ",".join((*CURRENT_WEATHER_FIELDS, "is_day")),
        })
    current = (payload or {}).get("current") or {}
    if current.get("temperature_2m") is None:
        return None

    code = current.get("weather_code")
    return {
        "temp": current["temperature_2m"],
        "feels_like": current.get("apparent_temperature"),
        "humidity": current.get("relative_humidity_2m"),
        "condition": WEATHER_CODES.get(code, "Unknown"),
        "condition_type": str(code) if code is not None else "UNKNOWN",
        "wind_speed": current.get("wind_speed_10m"),
        "wind_direction": current.get("wind_direction_10m"),
        "uv_index": current.get("uv_index"),
        "is_daytime": bool(current.get("is_day", 1)),
        "source": "open_meteo",
        "model_valid_at": _model_timestamp(payload, current),
        "fetched_at": payload.get("_fetched_at"),
    }


def _current_payload(url: str, params: dict, timeout: float = 4.0) -> dict | list | None:
    try:
        response = httpx.get(url, params=params, timeout=timeout)
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError):
        return None
    return payload if isinstance(payload, (dict, list)) else None


def _current(url: str, params: dict) -> dict | None:
    payload = _current_payload(url, params)
    if not isinstance(payload, dict) or not isinstance(payload.get("current"), dict):
        return None
    payload["_fetched_at"] = datetime.now(timezone.utc).isoformat()
    return payload


def _air_reading(payload: dict | None, fetched_at: str) -> dict | None:
    current = payload.get("current") if payload else None
    if not isinstance(current, dict):
        return None
    estimated = particulate_air_quality({field: current.get(field) for field in POLLUTANT_AIR_FIELDS}, "open_meteo")
    if estimated is None:
        return None
    return {**estimated, "model_valid_at": _model_timestamp(payload, current),
            "fetched_at": fetched_at}


def get_open_meteo_air(lat: float, lon: float) -> dict | None:
    params = {"latitude": lat, "longitude": lon, "domains": "cams_global"}
    payload = _current(AIR_URL, {**params, "current": ",".join(AIR_FIELDS)})
    if reading := _air_reading(payload, datetime.now(timezone.utc).isoformat()):
        return reading
    payload = _current(AIR_URL, {**params, "cell_selection": "nearest", "current": "pm2_5,pm10"})
    return _air_reading(payload, datetime.now(timezone.utc).isoformat())


def get_open_meteo_air_batch(points: list[tuple[float, float]]) -> dict[tuple[float, float], dict]:
    payload = _current_payload(AIR_URL, {
        "latitude": ",".join(str(lat) for lat, _ in points),
        "longitude": ",".join(str(lon) for _, lon in points),
        "domains": "cams_global", "current": "pm2_5,pm10",
    }, timeout=2.5)
    rows = payload if isinstance(payload, list) else [payload]
    if len(rows) != len(points):
        return {}
    fetched_at = datetime.now(timezone.utc).isoformat()
    return {point: reading for point, row in zip(points, rows)
            if isinstance(row, dict) and (reading := _air_reading(row, fetched_at)) is not None}


def _forecast_risk(aqi: int, heat: float, uv: float, condition: str) -> tuple[float, str, str]:
    weather = weather_safety(heat, condition)
    heat_risk = min(100, max(0, heat - 27) * 6)
    uv_risk = min(100, uv * 10)
    risk = 0.6 * (100 - aqi_safety_score(aqi)) + 0.25 * heat_risk + 0.15 * uv_risk
    if weather["safe"] is False:
        return 100 + risk, "UNSAFE", weather["advice"]
    if aqi > 100:
        return risk, "UNSAFE", air_safety(aqi)["advice"]
    if aqi > 50 or heat >= 32 or uv >= 3:
        return risk, "CAUTION", "Limit prolonged exposure and check local conditions."
    return risk, "SAFE", "Lower forecast risk for outdoor activity."


def select_safe_activity_window(hours: list[dict], now: datetime | None = None) -> dict | None:
    timed_hours = sorted((datetime.fromisoformat(hour["time"]), index) for index, hour in enumerate(hours))
    best = None
    for (start, first), (second_start, second) in zip(timed_hours, timed_hours[1:]):
        if (now is not None and start < now) or not 6 <= start.hour <= 18 or start.minute:
            continue
        if second_start - start != timedelta(hours=1):
            continue
        pair = [hours[first], hours[second]]
        if any(hour["risk_score"] is None for hour in pair):
            continue
        risk = sum(hour["risk_score"] for hour in pair) / 2
        if best is None or risk < best["risk_score"]:
            verdict = max((hour["verdict"] for hour in pair), key=("SAFE", "CAUTION", "UNSAFE").index)
            best = {
                "start": start.isoformat(timespec="minutes"),
                "end": (start + timedelta(hours=2)).isoformat(timespec="minutes"),
                "risk_score": risk,
                "verdict": verdict,
            }
    if best is not None:
        best["risk_score"] = round(best["risk_score"], 1)
    return best


@lru_cache(maxsize=1)
def load_aqi_bias_model() -> dict:
    import joblib

    try:
        bundle = joblib.load(BIAS_MODEL_PATH)
        if bundle.get("model_version") in ("aqi-pm25-residual-lightgbm-v2", "aqi-pm25-residual-lightgbm-v1"):
            return bundle
    except (OSError, ValueError, EOFError, ImportError, AttributeError):
        pass
    return {}


def _finite_or_nan(value: object) -> float:
    if isinstance(value, (int, float)) and isfinite(value):
        return float(value)
    return float("nan")


def _predict_residuals(model, rows):
    try:
        return model.predict(rows, num_threads=1)
    except TypeError:
        return model.predict(rows)


def _bias_corrections(lat: float, lon: float, weather: dict, air: dict) -> tuple[dict, float | None, str | None, str | None]:
    bundle = load_aqi_bias_model()
    if not bundle:
        return {}, None, None, None
    import pandas as pd

    version = bundle.get("model_version")
    stations = bundle.get("stations") or {}
    metrics = bundle.get("metrics") or {}

    if version == "aqi-pm25-residual-lightgbm-v2":
        if not (INDIA_LAT_BOUNDS[0] <= lat <= INDIA_LAT_BOUNDS[1] and INDIA_LON_BOUNDS[0] <= lon <= INDIA_LON_BOUNDS[1]):
            return {}, None, None, None
        nearest_km = min(
            (haversine_km(lat, lon, st["latitude"], st["longitude"]) for st in stations.values()),
            default=float("inf"),
        )
        pan_india = bool(bundle.get("pan_india_eligible") or metrics.get("pan_india_eligible"))
        if nearest_km <= 25:
            scope = "local_station"
        elif pan_india:
            scope = "pan_india"
        else:
            return {}, None, None, None

        core_fields = ("pm2_5", "temperature_2m", "relative_humidity_2m", "wind_speed_10m")
        records = {}
        for timestamp, pollutant in air.items():
            if timestamp not in weather:
                continue
            values = pollutant | weather[timestamp]
            if any(not isinstance(values.get(name), (int, float)) or not isfinite(values[name]) for name in core_fields):
                continue
            pm25 = float(values["pm2_5"])
            pm10 = _finite_or_nan(values.get("pm10"))
            wind_spd = float(values["wind_speed_10m"])
            wind_dir = _finite_or_nan(values.get("wind_direction_10m"))
            blh = _finite_or_nan(values.get("boundary_layer_height"))
            if isfinite(wind_dir):
                wind_rad = radians(wind_dir)
                wind_u = -wind_spd * sin(wind_rad)
                wind_v = -wind_spd * cos(wind_rad)
            else:
                wind_u = float("nan")
                wind_v = float("nan")
            dt = datetime.fromisoformat(timestamp)
            hour_angle = 2 * pi * (dt.hour + dt.minute / 60.0) / 24.0
            doy_angle = 2 * pi * dt.timetuple().tm_yday / 365.25
            records[timestamp] = {
                "pm2_5": pm25,
                "pm10": pm10,
                "nitrogen_dioxide": _finite_or_nan(values.get("nitrogen_dioxide")),
                "ozone": _finite_or_nan(values.get("ozone")),
                "sulphur_dioxide": _finite_or_nan(values.get("sulphur_dioxide")),
                "carbon_monoxide": _finite_or_nan(values.get("carbon_monoxide")),
                "dust": _finite_or_nan(values.get("dust")),
                "aerosol_optical_depth": _finite_or_nan(values.get("aerosol_optical_depth")),
                "temperature_2m": float(values["temperature_2m"]),
                "relative_humidity_2m": float(values["relative_humidity_2m"]),
                "wind_speed_10m": wind_spd,
                "wind_direction_10m": wind_dir,
                "boundary_layer_height": blh,
                "surface_pressure": _finite_or_nan(values.get("surface_pressure")),
                "wind_u": wind_u,
                "wind_v": wind_v,
                "ventilation_index": blh * wind_spd if isfinite(blh) else float("nan"),
                "pm_ratio": pm25 / (pm10 + 1.0) if isfinite(pm10) else float("nan"),
                "latitude": float(lat),
                "longitude": float(lon),
                "local_hour_sin": sin(hour_angle),
                "local_hour_cos": cos(hour_angle),
                "day_of_year_sin": sin(doy_angle),
                "day_of_year_cos": cos(doy_angle),
            }
        if not records:
            return {}, None, None, None
        rows = pd.DataFrame.from_dict(records, orient="index")[bundle["feature_columns"]]
        try:
            residuals = _predict_residuals(bundle["model"], rows)
        except (KeyError, ValueError, TypeError):
            return {}, None, None, None
        improvement = (
            (metrics.get("spatial_cv") or {}).get("mae_reduction_pct")
            if scope == "pan_india"
            else metrics.get("mae_reduction_pct")
        )
        return (
            {
                timestamp: max(0.0, records[timestamp]["pm2_5"] + float(residual))
                for timestamp, residual in zip(rows.index, residuals)
                if isfinite(residual)
            },
            improvement,
            scope,
            version,
        )

    # Legacy v1 fallback compatibility
    if not stations:
        return {}, None, None, None
    distances = {
        city: haversine_km(lat, lon, station["latitude"], station["longitude"])
        for city, station in stations.items()
    }
    city = min(distances, key=distances.__getitem__)
    if distances[city] > 25:
        return {}, None, None, None
    records = {}
    for timestamp, pollutant in air.items():
        if timestamp not in weather:
            continue
        values = pollutant | weather[timestamp]
        fields = ("pm2_5", "pm10", "nitrogen_dioxide", "ozone", "temperature_2m",
                  "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m")
        if any(not isinstance(values.get(name), (int, float)) or not isfinite(values[name]) for name in fields):
            continue
        angle = 2 * pi * datetime.fromisoformat(timestamp).hour / 24
        records[timestamp] = values | {
            "city_code": metrics["city_codes"][city], "local_hour_sin": sin(angle), "local_hour_cos": cos(angle),
        }
    if not records:
        return {}, None, None, None
    rows = pd.DataFrame.from_dict(records, orient="index")[bundle["feature_columns"]]
    try:
        residuals = _predict_residuals(bundle["model"], rows)
    except (KeyError, ValueError, TypeError):
        return {}, None, None, None
    return (
        {
            timestamp: max(0.0, records[timestamp]["pm2_5"] + float(residual))
            for timestamp, residual in zip(rows.index, residuals)
            if isfinite(residual)
        },
        metrics.get("mae_reduction_pct"),
        "local_station",
        version,
    )


def get_forecast(lat: float, lon: float, profile: str = "general") -> dict | None:
    weather = _load(WEATHER_URL, lat, lon)
    air = _load(AIR_URL, lat, lon)
    if weather is None or air is None:
        return None

    air_by_time = _hourly_rows(air, AIR_FIELDS)
    weather_by_time = _hourly_rows(weather, WEATHER_FIELDS)
    corrected_pm25, improvement, scope, model_version = _bias_corrections(lat, lon, weather_by_time, air_by_time)
    hours = []
    for timestamp, conditions in weather_by_time.items():
        raw_air = air_by_time.get(timestamp, {})
        pollutants = {field: raw_air.get(field) for field in POLLUTANT_AIR_FIELDS if raw_air.get(field) is not None}
        if timestamp in corrected_pm25:
            pollutants = {**pollutants, "pm2_5": corrected_pm25[timestamp]}
        estimate = particulate_air_quality(pollutants, "open_meteo")
        aqi = estimate["aqi"] if estimate else None
        temperature = conditions["temperature_2m"]
        heat = conditions["apparent_temperature"]
        uv = conditions["uv_index"]
        condition = WEATHER_CODES.get(conditions["weather_code"], "Unknown")
        if aqi is None or temperature is None or uv is None:
            risk, verdict, advice = None, "CAUTION", "Forecast data is incomplete."
        else:
            risk, verdict, advice = _forecast_risk(aqi, heat if heat is not None else temperature, uv, condition)
        hours.append({
            "time": timestamp, "aqi": aqi, "temperature": temperature, "uv_index": uv,
            "condition": condition, "risk_score": risk, "verdict": verdict, "advice": advice,
            "feels_like": heat, "humidity": conditions["relative_humidity_2m"],
            "weather_code": conditions["weather_code"], "wind_speed": conditions["wind_speed_10m"],
            "wind_direction": conditions["wind_direction_10m"], "pollutants": pollutants,
            "bias_corrected": timestamp in corrected_pm25,
        })

    if not any(hour["risk_score"] is not None for hour in hours):
        return None
    local_time = (weather.get("current") or {}).get("time")
    now = datetime.fromisoformat(local_time) if local_time else None
    return {
        "source": "open_meteo",
        "aqi_basis": "particulate_estimate",
        "bias_corrected": bool(corrected_pm25),
        "correction_scope": scope if corrected_pm25 else None,
        "bias_model_version": model_version if corrected_pm25 else None,
        "model_mae_improvement_pct": improvement if corrected_pm25 else None,
        "timezone": weather["timezone"],
        "fetched_at": weather.get("_fetched_at"),
        "profile": profile,
        "hours": hours,
        "safe_activity_window": select_safe_activity_window(hours, now),
    }
