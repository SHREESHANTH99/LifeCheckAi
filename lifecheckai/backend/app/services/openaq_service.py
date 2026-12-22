from datetime import datetime, timedelta, timezone
from math import isfinite
import ssl
from threading import Lock
from time import monotonic

import certifi
import httpx

from lifecheckai.backend.app.config import OPENAQ_API_KEY
from lifecheckai.backend.app.services.open_meteo_service import particulate_air_quality
from lifecheckai.backend.app.utils.rules import haversine_km

LOCATIONS_URL = "https://api.openaq.org/v3/locations"
_tls_lock = Lock()
_tls_context: ssl.SSLContext | None = None


def _shared_tls() -> ssl.SSLContext:
    global _tls_context
    with _tls_lock:
        if _tls_context is None:
            _tls_context = ssl.create_default_context(cafile=certifi.where())
        return _tls_context


def _station_distance(station: dict, lat: float, lon: float) -> float:
    coordinates = station.get("coordinates") or {}
    latitude, longitude = coordinates.get("latitude"), coordinates.get("longitude")
    if isinstance(latitude, (int, float)) and isinstance(longitude, (int, float)):
        if -90 <= latitude <= 90 and -180 <= longitude <= 180:
            return haversine_km(lat, lon, latitude, longitude)
    meters = station.get("distance")
    return meters / 1000 if isinstance(meters, (int, float)) and meters >= 0 else float("inf")


def _particulate_sensors(station: dict) -> dict[int, str]:
    sensors = {}
    for sensor in station.get("sensors") or []:
        parameter = sensor.get("parameter") or {}
        name = parameter.get("name")
        name = "pm2_5" if name == "pm25" else name
        units = (parameter.get("units") or "").lower().replace("µ", "u").replace("μ", "u").replace("³", "3")
        if name in {"pm2_5", "pm10"} and units == "ug/m3" and sensor.get("id") is not None:
            sensors[sensor["id"]] = name
    return sensors


def _results(client: httpx.Client, url: str, **kwargs) -> list[dict]:
    response = client.get(url, **kwargs)
    response.raise_for_status()
    return response.json().get("results") or []


def _fresh_timestamp(value: str | None, now: datetime) -> datetime | None:
    try:
        timestamp = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    return timestamp if timestamp.tzinfo and now - timedelta(days=1) <= timestamp <= now else None


def get_openaq_air(lat: float, lon: float) -> dict | None:
    if not OPENAQ_API_KEY:
        return None

    now = datetime.now(timezone.utc)
    try:
        with httpx.Client(headers={"X-API-Key": OPENAQ_API_KEY}, timeout=4.0, verify=_shared_tls()) as client:
            deadline = monotonic() + 6
            stations = _results(
                client, LOCATIONS_URL, params={"coordinates": f"{lat},{lon}", "radius": 25000, "limit": 100}
            )
            nearby = sorted(
                ((_station_distance(station, lat, lon), station) for station in stations),
                key=lambda pair: pair[0],
            )
            for distance, station in nearby:
                latest_report = (station.get("datetimeLast") or {}).get("utc")
                if station.get("isMobile") or (latest_report and _fresh_timestamp(latest_report, now) is None):
                    continue
                sensors = _particulate_sensors(station)
                if distance > 25 or not sensors or station.get("id") is None:
                    continue

                try:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        return None
                    latest = _results(client, f"{LOCATIONS_URL}/{station['id']}/latest", timeout=remaining)
                except httpx.HTTPStatusError as error:
                    if error.response.status_code in {401, 403, 429}:
                        return None
                    continue
                except (ValueError, AttributeError):
                    continue

                readings: dict[str, tuple[datetime, float]] = {}
                for measurement in latest:
                    name = sensors.get(measurement.get("sensorsId"))
                    value = measurement.get("value")
                    if not name or not isinstance(value, (int, float)) or not isfinite(value) or value < 0:
                        continue
                    timestamp = _fresh_timestamp((measurement.get("datetime") or {}).get("utc"), now)
                    if timestamp is None:
                        continue
                    if name not in readings or timestamp > readings[name][0]:
                        readings[name] = (timestamp, value)

                result = particulate_air_quality({name: reading[1] for name, reading in readings.items()}, "openaq_v3")
                if result is not None:
                    dominant = result["dominant_pollutant"]
                    primary = "pm2_5" if dominant == "pm25" else dominant
                    return {
                        **result,
                        "observed_at": readings[primary][0].isoformat(),
                        "fetched_at": datetime.now(timezone.utc).isoformat(),
                        "station_name": station.get("name") or f"Station {station['id']}",
                        "station_distance_km": round(distance, 2),
                        "provenance": "Particulate AQI estimate calculated from nearby OpenAQ ground measurements.",
                    }
    except (httpx.HTTPError, ValueError, TypeError, AttributeError):
        return None
    return None
