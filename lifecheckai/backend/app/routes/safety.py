from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query

from lifecheckai.backend.app.config import SCHEDULER_CITIES
from lifecheckai.backend.app.models.safety_model import (
    Air,
    AlertItem,
    Overall,
    SafetyResponse,
    Water,
    Weather,
)
from lifecheckai.backend.app.services.air_service import get_air_quality
from lifecheckai.backend.app.services.db_service import (
    get_all_cities,
    get_city_data,
    push_shared_alert,
    save_city_data,
)
import time
from lifecheckai.backend.app.services.firms_service import get_nearby_fires
from lifecheckai.backend.app.services.maps_service import get_coordinates
from lifecheckai.backend.app.services.maps_service import get_place_from_coordinates
from lifecheckai.backend.app.services.maps_service import suggest_locations
from lifecheckai.backend.app.services.open_meteo_service import get_forecast
from lifecheckai.backend.app.services.pollen_service import get_pollen
from lifecheckai.backend.app.services.runtime_state import (
    record_alerts,
    record_aqi,
    record_snapshot,
)
from lifecheckai.backend.app.services.water_service import analyze_trend, get_state_data
from lifecheckai.backend.app.services.weather_service import get_weather
from lifecheckai.backend.app.utils.alerts import generate_alerts
from lifecheckai.backend.app.utils.rules import (
    air_safety,
    aqi_safety_score,
    overall_safety,
    pollen_safety,
    weather_safety,
)

router = APIRouter(prefix="/api", tags=["Safety"])


def _predict_aqi(history: list[int | float]) -> str:
    if len(history) < 2:
        return "Unknown"

    if history[-1] > history[-2]:
        return "Increasing pollution"

    return "Stable"


def _robust_save(city_key: str, data: dict) -> bool:
    if save_city_data(city_key, data):
        return True
    
    print(f"[WARNING] SpaceTimeDB save failed for {city_key}. Retrying...")
    time.sleep(0.5)
    
    if save_city_data(city_key, data):
        return True
        
    print(f"[ERROR] SpaceTimeDB save completely failed for {city_key}")
    return False


def get_city_safety_snapshot(city: str, allow_partial: bool = False) -> dict:
    city_key = city.strip().lower()

    cached = get_city_data(city_key)
    if cached and _is_v2_snapshot(cached):
        normalized_cached = _normalize_snapshot_payload(cached, city)
        sync_degraded = False
        if normalized_cached != cached:
            if not _robust_save(city_key, normalized_cached):
                sync_degraded = True
        return {
            "source": "realtime_cache",
            "cache_hit": True,
            "realtime_sync": "degraded" if sync_degraded else "ok",
            **normalized_cached,
        }

    coords = get_coordinates(city)
    if not coords:
        raise HTTPException(status_code=404, detail=f"City '{city}' not found")

    lat = coords["lat"]
    lon = coords["lon"]

    weather_data = get_weather(lat, lon)
    air_data = get_air_quality(lat, lon)
    pollen_data = get_pollen(lat, lon)

    if not allow_partial:
        if not weather_data:
            raise HTTPException(status_code=502, detail="Weather data unavailable")

        if not air_data:
            raise HTTPException(status_code=502, detail="Air quality data unavailable")

    result = _build_snapshot(
        city=city,
        coords=coords,
        weather_data=weather_data,
        air_data=air_data,
        pollen_data=pollen_data,
    )

    sync_degraded = False
    if air_data and weather_data:
        if not _robust_save(city_key, result):
            sync_degraded = True

    return {
        "source": "live",
        "cache_hit": False,
        "realtime_sync": "degraded" if sync_degraded else "ok",
        **result,
    }


@router.get("/check-safety", response_model=SafetyResponse)
def check_safety(city: str = Query(..., description="City name to check safety for")):
    payload = get_city_safety_snapshot(city)
    return SafetyResponse(**payload)


@router.get("/check-safety-by-coordinates", response_model=SafetyResponse)
def check_safety_by_coordinates(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
):
    resolved = get_place_from_coordinates(lat, lon) or {}
    city = str(resolved.get("city") or "Current Location")

    weather_data = get_weather(lat, lon)
    air_data = get_air_quality(lat, lon)
    pollen_data = get_pollen(lat, lon)

    if not weather_data:
        raise HTTPException(status_code=502, detail="Weather data unavailable")
    if not air_data:
        raise HTTPException(status_code=502, detail="Air quality data unavailable")

    coords = {
        "lat": lat,
        "lon": lon,
        "formatted_address": resolved.get("formatted_address") or city,
        "geocoding": resolved.get("geocoding")
        or {
            "provider": "coordinate_input",
            "match": "precise",
            "confidence": 1.0,
            "source": "browser_geolocation",
        },
    }

    payload = _build_snapshot(
        city=city,
        coords=coords,
        weather_data=weather_data,
        air_data=air_data,
        pollen_data=pollen_data,
    )

    return SafetyResponse(**payload)


@router.get("/cities/live")
def live_cities():
    """
    Returns all currently cached city safety states.
    Powers multi-city real-time dashboard.
    """
    cities = _load_live_cities()
    return {
        "count": len(cities),
        "cities": cities,
    }


@router.get("/location-suggestions")
def location_suggestions(
    q: str = Query(..., min_length=2, description="Partial city/location query"),
    limit: int = Query(8, ge=1, le=12),
):
    suggestions = suggest_locations(q, limit)
    return {
        "query": q,
        "count": len(suggestions),
        "suggestions": suggestions,
    }


@router.get("/forecast")
def forecast(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    profile: Literal["general"] = "general",
):
    result = get_forecast(lat, lon, profile)
    if result is None:
        raise HTTPException(status_code=502, detail="Environmental forecast unavailable")
    return result


@router.get("/hazards/fires")
def nearby_fires(
    lat: float = Query(..., ge=-90, le=90),
    lon: float = Query(..., ge=-180, le=180),
    radius_km: float = Query(300, gt=0),
):
    return {"source": "NASA FIRMS", "fires": get_nearby_fires(lat, lon, radius_km)}


def _is_v2_snapshot(snapshot: dict) -> bool:
    return "air" in snapshot and "weather" in snapshot and "alerts" in snapshot


def _load_live_cities() -> list[dict]:
    cities = get_all_cities()
    existing_keys = {str(row.get("city", "")).strip().lower() for row in cities}
    missing_cities = [
        city for city in SCHEDULER_CITIES if city.strip().lower() not in existing_keys
    ]

    if missing_cities:
        for city in missing_cities:
            try:
                get_city_safety_snapshot(city, True)
            except Exception as exc:
                print(f"[LIVE CITIES WARMUP ERROR] {city}: {exc}")
        cities = get_all_cities()

    normalized: list[dict] = []
    for row in cities:
        try:
            snapshot = row.get("data")
            if not isinstance(snapshot, dict) or not _is_v2_snapshot(snapshot):
                continue

            city_name = str(row.get("city") or snapshot.get("city") or "").strip()
            normalized_snapshot = _normalize_snapshot_payload(snapshot, city_name)
            if normalized_snapshot != snapshot and city_name:
                _robust_save(city_name.lower(), normalized_snapshot)

            normalized.append(
                {
                    "city": normalized_snapshot.get("city") or city_name,
                    "data": normalized_snapshot,
                    "age_seconds": row.get("age_seconds", 0),
                }
            )
        except Exception as exc:
            print(f"[LIVE CITIES ROW ERROR] Failed to normalize {row.get('city')}: {exc}")
            # Add degraded data so frontend knows the city is failing instead of dropping it or crashing
            city_name = str(row.get("city") or "Unknown").strip()
            if city_name:
                normalized.append({
                    "city": city_name,
                    "data": {"city": city_name, "error": True, "realtime_sync": "degraded"},
                    "age_seconds": row.get("age_seconds", 0),
                    "error": True
                })

    return sorted(
        normalized,
        key=lambda row: str(row.get("city", "")).lower(),
    )


def _build_snapshot(
    *,
    city: str,
    coords: dict,
    weather_data: dict | None,
    air_data: dict | None,
    pollen_data: dict | None,
) -> dict:
    aqi = (air_data or {}).get("aqi")
    air_result = air_safety(aqi)
    weather_result = weather_safety(
        weather_data.get("temp") if weather_data else None,
        (weather_data or {}).get("condition") or "",
    )
    pollen_result = pollen_safety(pollen_data) or {}
    verdict = overall_safety(air_result, weather_result, pollen_result)

    water_summary = analyze_trend(get_state_data(city, coords.get("formatted_address")))

    air = Air(
        aqi=aqi,
        status=air_result["level"],
        advice=air_result.get("advice"),
        category=air_result["level"] if aqi is not None else None,
        dominant_pollutant=air_data.get("dominant_pollutant") if air_data else None,
    )
    weather = Weather(
        temp=weather_data.get("temp") if weather_data else None,
        condition=(weather_data or {}).get("condition") or "Unknown",
        status=weather_result.get("level") or "Unknown",
        advice=weather_result.get("advice"),
        feels_like=weather_data.get("feels_like") if weather_data else None,
        humidity=weather_data.get("humidity") if weather_data else None,
        uv_index=(weather_data or {}).get("uv_index"),
    )
    water = Water(**water_summary) if water_summary else None

    history = record_aqi(city, air.aqi)
    prediction = _predict_aqi(history)

    alert_seed = {
        "city": city,
        "air": air.model_dump(),
        "weather": weather.model_dump(),
        "water": water.model_dump() if water else None,
    }
    alerts = generate_alerts(alert_seed)
    record_alerts(city, alerts)

    for alert in alerts:
        severity = str(alert.get("level", "info")).lower()
        if severity in {"critical", "high"}:
            push_shared_alert(city, severity, str(alert.get("message", "Safety alert")))

    timestamp = datetime.now(timezone.utc).isoformat()
    pollen = {"types": pollen_data, **pollen_result}

    response = SafetyResponse(
        city=city,
        formatted_address=coords.get("formatted_address"),
        coordinates={
            "lat": coords["lat"],
            "lon": coords["lon"],
        },
        geocoding=coords.get("geocoding"),
        overall=Overall(**verdict),
        air=air,
        weather=weather,
        water=water,
        alerts=[
            AlertItem(
                city=city,
                timestamp=timestamp,
                type=alert["type"],
                level=alert["level"],
                message=alert["message"],
            )
            for alert in alerts
        ],
        prediction=prediction,
        pollen=pollen,
        **_snapshot_scores(alert_seed | {"pollen": pollen}),
    )
    payload = response.model_dump()
    record_snapshot(city, payload)
    return payload


def _snapshot_scores(snapshot: dict) -> dict:
    air = snapshot.get("air") or {}
    weather = snapshot.get("weather") or {}
    pollen = snapshot.get("pollen") or {}
    scores: list[tuple[float, float]] = []

    aqi = air.get("aqi")
    if aqi is not None:
        scores.append((aqi_safety_score(aqi), 0.6))

    weather_level = weather_safety(weather.get("temp"), weather.get("condition") or "")["level"]
    weather_score = {
        "Dangerous": 20, "High Risk": 35, "Extreme Heat": 20, "Heat Risk": 50,
        "Freezing": 55, "Cold Risk": 55, "Normal": 100,
    }.get(weather_level)
    if weather_score is not None:
        scores.append((weather_score, 0.2))

    uv = weather.get("uv_index")
    if uv is not None:
        scores.append((max(0, 100 - max(0, uv - 2) * 10), 0.1))

    pollen_score = {"None": 100, "Low": 90, "Moderate": 70, "High": 40, "Very High": 20}.get(
        pollen.get("level")
    )
    if pollen_score is not None:
        scores.append((pollen_score, 0.1))

    total_weight = sum(weight for _, weight in scores)
    weighted_score = sum(score * weight for score, weight in scores)
    outdoor_score = round(weighted_score / total_weight) if scores else 0
    return {
        "outdoor_score": float(outdoor_score),
        "composite_score": outdoor_score,
        "water_baseline_score": _water_baseline_score(snapshot.get("water") or {}),
        "data_incomplete": len(scores) < 2,
    }


def _water_baseline_score(water: dict) -> float | None:
    tds = water.get("latest_tds")
    if tds is None:
        tds = water.get("avg_tds")
    if tds is None:
        status = str(water.get("status") or "").strip().lower()
        return {
            "good": 100.0, "safe": 100.0, "moderate": 70.0,
            "poor": 35.0, "unsafe": 35.0, "very poor": 15.0,
        }.get(status)
    if tds > 3000:
        return 15.0
    if tds > 2000:
        return 35.0
    if tds > 500:
        return 70.0
    return 100.0


def _normalize_snapshot_payload(snapshot: dict, requested_city: str | None = None) -> dict:
    normalized = dict(snapshot)

    city_name = normalized.get("city")
    if not isinstance(city_name, str) or not city_name.strip():
        if requested_city:
            normalized["city"] = requested_city
    elif city_name.strip().islower():
        formatted = normalized.get("formatted_address")
        if isinstance(formatted, str) and formatted.strip():
            normalized["city"] = formatted.split(",")[0].strip()
        else:
            normalized["city"] = city_name.title()

    air = normalized.get("air") or {}
    weather = normalized.get("weather") or {}
    air_result = air_safety(air.get("aqi"))
    weather_result = weather_safety(weather.get("temp"), weather.get("condition") or "")
    normalized["air"] = {
        **air,
        "status": air_result["level"],
        "category": air_result["level"] if air.get("aqi") is not None else None,
        "advice": air_result["advice"],
    }
    normalized["overall"] = overall_safety(air_result, weather_result, normalized.get("pollen") or {})
    normalized.update(_snapshot_scores(normalized))

    return normalized
