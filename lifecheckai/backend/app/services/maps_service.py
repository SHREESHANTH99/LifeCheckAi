from __future__ import annotations

import re
from functools import lru_cache
from typing import Any

import requests

from lifecheckai.backend.app.config import GEOCODING_COUNTRY, GEOCODING_REGION, GOOGLE_API_KEY
import math
GEOCODING_URL = "https://maps.googleapis.com/maps/api/geocode/json"
REVERSE_GEOCODING_URL = "https://maps.googleapis.com/maps/api/geocode/json"

MOCK_COORDS = {
    "delhi": {"lat": 28.6139, "lon": 77.2090, "formatted_address": "New Delhi, Delhi, India"},
    "mumbai": {"lat": 19.0760, "lon": 72.8777, "formatted_address": "Mumbai, Maharashtra, India"},
    "bangalore": {"lat": 12.9716, "lon": 77.5946, "formatted_address": "Bengaluru, Karnataka, India"},
    "chennai": {"lat": 13.0827, "lon": 80.2707, "formatted_address": "Chennai, Tamil Nadu, India"},
    "kolkata": {"lat": 22.5726, "lon": 88.3639, "formatted_address": "Kolkata, West Bengal, India"},
    "pune": {"lat": 18.5204, "lon": 73.8567, "formatted_address": "Pune, Maharashtra, India"},
    "hyderabad": {"lat": 17.3850, "lon": 78.4867, "formatted_address": "Hyderabad, Telangana, India"},
}

INDIA_STATES_AND_UTS = [
    "Andhra Pradesh",
    "Arunachal Pradesh",
    "Assam",
    "Bihar",
    "Chhattisgarh",
    "Goa",
    "Gujarat",
    "Haryana",
    "Himachal Pradesh",
    "Jharkhand",
    "Karnataka",
    "Kerala",
    "Madhya Pradesh",
    "Maharashtra",
    "Manipur",
    "Meghalaya",
    "Mizoram",
    "Nagaland",
    "Odisha",
    "Punjab",
    "Rajasthan",
    "Sikkim",
    "Tamil Nadu",
    "Telangana",
    "Tripura",
    "Uttar Pradesh",
    "Uttarakhand",
    "West Bengal",
    "Andaman and Nicobar Islands",
    "Chandigarh",
    "Dadra and Nagar Haveli and Daman and Diu",
    "Delhi",
    "Jammu and Kashmir",
    "Ladakh",
    "Lakshadweep",
    "Puducherry",
]


def _clean_query(city: str) -> str:
    cleaned = re.sub(r"\s+", " ", city.strip())
    return cleaned


def calculate_distance(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate the great circle distance in kilometers between two points on the earth."""
    R = 6371.0  # Earth radius in kilometers

    lat1_rad, lon1_rad = math.radians(lat1), math.radians(lon1)
    lat2_rad, lon2_rad = math.radians(lat2), math.radians(lon2)

    dlat = lat2_rad - lat1_rad
    dlon = lon2_rad - lon1_rad

    a = math.sin(dlat / 2)**2 + math.cos(lat1_rad) * math.cos(lat2_rad) * math.sin(dlon / 2)**2
    c = 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))

    return round(R * c, 2)


def _safe_str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _result_score(result: dict, cleaned_query: str) -> float:
    types = result.get("types") or []
    components = result.get("address_components") or []
    formatted_address = _safe_str(result.get("formatted_address")).lower()

    score = 0.0

    if "locality" in types:
        score += 4.0
    if "administrative_area_level_2" in types:
        score += 2.0
    if "administrative_area_level_1" in types:
        score += 1.5
    if "country" in types:
        score -= 3.0

    location_type = _safe_str((result.get("geometry") or {}).get("location_type"))
    if location_type == "ROOFTOP":
        score += 1.5
    elif location_type == "RANGE_INTERPOLATED":
        score += 0.8

    if result.get("partial_match"):
        score -= 1.2

    query_lower = cleaned_query.lower()
    if query_lower and query_lower in formatted_address:
        score += 2.0

    for component in components:
        long_name = _safe_str(component.get("long_name")).lower()
        short_name = _safe_str(component.get("short_name")).lower()
        c_types = component.get("types") or []
        if query_lower and (query_lower == long_name or query_lower == short_name):
            score += 1.8
            if "locality" in c_types:
                score += 1.2

    return score


def _best_result(results: list[dict], cleaned_query: str) -> dict | None:
    if not results:
        return None

    ranked = sorted(results, key=lambda row: _result_score(row, cleaned_query), reverse=True)
    return ranked[0]


def _confidence_from_result(result: dict, cleaned_query: str) -> float:
    score = _result_score(result, cleaned_query)
    normalized = max(0.0, min(1.0, (score + 1.0) / 8.0))
    return round(normalized, 2)


class LocationLookupUnavailable(Exception):
    pass


class _LocationNotFound(Exception):
    pass


SEED_ALIASES = {"new delhi": "delhi", "bengaluru": "bangalore"}
SEED_NAMES = {"bangalore": "Bengaluru"}


def _mock_payload(city: str) -> dict | None:
    key = _clean_query(city).casefold()
    key = SEED_ALIASES.get(key, key)
    row = MOCK_COORDS.get(key)
    if row is None:
        return None
    return {
        **row,
        "city": SEED_NAMES.get(key, key.title()),
        "geocoding_fallback": True,
        "geocoding": {"provider": "local_catalog", "match": "city_center", "source": "city_catalog"},
    }


def _request_geocode(params: dict) -> dict | None:
    try:
        response = requests.get(GEOCODING_URL, params=params, timeout=5)
        response.raise_for_status()
        return response.json()
    except (requests.RequestException, ValueError):
        return None


def coordinates_in_scope(lat: float, lon: float) -> bool:
    return 6 <= lat <= 38 and 68 <= lon <= 98


def _in_country(result: dict) -> bool:
    return any(
        "country" in (component.get("types") or [])
        and _safe_str(component.get("short_name")).casefold() == GEOCODING_COUNTRY.casefold()
        for component in result.get("address_components") or []
    )


def _resolved_city(result: dict) -> str | None:
    components = result.get("address_components") or []
    for kind in ("locality", "postal_town", "administrative_area_level_2"):
        for component in components:
            if kind in (component.get("types") or []) and component.get("long_name"):
                return component["long_name"]
    return None


@lru_cache(maxsize=512)
def _get_coordinates_cached(cleaned_city: str) -> dict:
    seed = _mock_payload(cleaned_city)
    if seed is not None:
        return seed
    if not GOOGLE_API_KEY or GOOGLE_API_KEY == "dummy":
        raise LocationLookupUnavailable

    data = _request_geocode({
        "address": cleaned_city, "key": GOOGLE_API_KEY, "region": GEOCODING_REGION,
        "components": f"country:{GEOCODING_COUNTRY}",
    })
    status = (data or {}).get("status")
    if status == "ZERO_RESULTS":
        raise _LocationNotFound
    if status != "OK":
        raise LocationLookupUnavailable

    matches = [
        result for result in data.get("results") or []
        if _in_country(result) and not result.get("partial_match")
    ]
    result = _best_result(matches, cleaned_city)
    if result is None:
        raise _LocationNotFound
    location = (result.get("geometry") or {}).get("location") or {}
    lat, lon = location.get("lat"), location.get("lng")
    if not isinstance(lat, (int, float)) or not isinstance(lon, (int, float)):
        raise LocationLookupUnavailable
    if not coordinates_in_scope(lat, lon):
        raise _LocationNotFound

    address = result.get("formatted_address") or cleaned_city
    return {
        "lat": lat, "lon": lon, "city": _resolved_city(result) or address.split(",")[0].strip(),
        "formatted_address": address,
        "geocoding": {"provider": "google", "match": "geocoded",
                      "place_id": result.get("place_id"), "source": "google_geocoding"},
    }


def get_coordinates(city: str) -> dict | None:
    cleaned_city = _clean_query(city).casefold()
    if not cleaned_city:
        return None
    try:
        return dict(_get_coordinates_cached(cleaned_city))
    except _LocationNotFound:
        return None


def get_place_from_coordinates(lat: float, lon: float) -> dict | None:
    if not coordinates_in_scope(lat, lon):
        return None
    if GOOGLE_API_KEY and GOOGLE_API_KEY != "dummy":
        data = _request_geocode({
            "latlng": f"{lat},{lon}", "key": GOOGLE_API_KEY,
            "result_type": "locality|administrative_area_level_2", "region": GEOCODING_REGION,
        })
        if data and data.get("status") == "OK":
            result = next((row for row in data.get("results") or [] if _in_country(row)), None)
            if result is None:
                return None
            city = _resolved_city(result)
            if city:
                return {
                    "city": city,
                    "formatted_address": result.get("formatted_address") or city,
                    "geocoding": {"provider": "google", "match": "reverse_geocode",
                                  "source": "google_reverse_geocoding"},
                }

    nearest = min(MOCK_COORDS, key=lambda key: calculate_distance(lat, lon, MOCK_COORDS[key]["lat"], MOCK_COORDS[key]["lon"]))
    seed = MOCK_COORDS[nearest]
    if calculate_distance(lat, lon, seed["lat"], seed["lon"]) <= 25:
        return {
            "city": SEED_NAMES.get(nearest, nearest.title()),
            "formatted_address": seed["formatted_address"],
            "geocoding": {"provider": "local_catalog", "match": "near_city_center", "source": "city_catalog"},
        }
    return {
        "city": "Selected coordinates",
        "formatted_address": f"{lat:.3f}, {lon:.3f}",
        "geocoding": {"provider": "coordinate_input", "match": "unresolved_city", "source": "browser_geolocation"},
    }


def suggest_locations(query: str, limit: int = 8) -> list[dict]:
    cleaned_query = _clean_query(query)
    if not cleaned_query:
        return []

    safe_limit = max(1, min(limit, 12))

    state_fallback = [
        {
            "city": state,
            "formatted_address": f"{state}, India",
            "lat": None,
            "lon": None,
            "confidence": 0.45,
        }
        for state in INDIA_STATES_AND_UTS
        if cleaned_query.lower() in state.lower()
    ]

    if not GOOGLE_API_KEY or GOOGLE_API_KEY == "dummy":
        matches = []
        for name, row in MOCK_COORDS.items():
            if cleaned_query.lower() in name:
                matches.append(
                    {
                        "city": SEED_NAMES.get(name, name.title()),
                        "formatted_address": row.get("formatted_address") or name.title(),
                        "lat": row.get("lat"),
                        "lon": row.get("lon"),
                        "confidence": 0.5,
                    }
                )
        return (state_fallback + matches)[:safe_limit]

    params = {
        "address": cleaned_query,
        "key": GOOGLE_API_KEY,
        "region": GEOCODING_REGION,
    }
    if GEOCODING_COUNTRY:
        params["components"] = f"country:{GEOCODING_COUNTRY}"

    data = _request_geocode(params)
    if not data or data.get("status") != "OK":
        return []

    results = [row for row in data.get("results") or [] if _in_country(row) and not row.get("partial_match")]
    ranked = sorted(results, key=lambda row: _result_score(row, cleaned_query), reverse=True)
    suggestions: list[dict] = []

    for result in ranked[: safe_limit * 2]:
        geometry = (result.get("geometry") or {}).get("location") or {}
        lat = geometry.get("lat")
        lon = geometry.get("lng")
        if lat is None or lon is None:
            continue

        components = result.get("address_components") or []
        city_name = None
        for component in components:
            c_types = component.get("types") or []
            if "locality" in c_types:
                city_name = component.get("long_name")
                break
            if "administrative_area_level_2" in c_types and not city_name:
                city_name = component.get("long_name")

        formatted = _safe_str(result.get("formatted_address"))
        city_value = _safe_str(city_name) or (formatted.split(",")[0].strip() if formatted else cleaned_query)
        confidence = _confidence_from_result(result, cleaned_query)

        suggestions.append(
            {
                "city": city_value,
                "formatted_address": formatted or city_value,
                "lat": lat,
                "lon": lon,
                "confidence": confidence,
                "place_id": result.get("place_id"),
            }
        )

    deduped = []
    for item in suggestions:
        signature = f"{item.get('city','').lower()}::{item.get('formatted_address','').lower()}"
        if any(
            f"{row.get('city','').lower()}::{row.get('formatted_address','').lower()}" == signature
            for row in deduped
        ):
            continue
        deduped.append(item)

    if len(deduped) < safe_limit:
        for state in state_fallback:
            signature = f"{state.get('city', '').lower()}::{state.get('formatted_address', '').lower()}"
            if any(
                f"{row.get('city', '').lower()}::{row.get('formatted_address', '').lower()}" == signature
                for row in deduped
            ):
                continue
            deduped.append(state)
            if len(deduped) >= safe_limit:
                break

    return deduped[:safe_limit]
