import csv
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from io import StringIO
from math import isfinite
from time import monotonic
from threading import Lock
from urllib.parse import quote

import httpx

from lifecheckai.backend.app.config import NASA_FIRMS_MAP_KEY
from lifecheckai.backend.app.utils.rules import haversine_km

AREA_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
CACHE_TTL_SECONDS = 30 * 60
_lock = Lock()
_last_attempt: str | None = None
_status = "unchecked"
_retry_at = 0.0


class FIRMSResponseError(ValueError):
    pass


def firms_status() -> dict:
    return {"status": _status if NASA_FIRMS_MAP_KEY else "missing_key", "checked_at": _last_attempt}


def parse_firms_csv(contents: str) -> list[dict]:
    detections = []
    rows = csv.DictReader(StringIO(contents.lstrip("\ufeff")))
    for row in rows:
        try:
            latitude = float(row["latitude"])
            longitude = float(row["longitude"])
            frp = float(row["frp"])
            confidence = row["confidence"].strip()
            acq_date = row["acq_date"].strip()
            acq_time = row["acq_time"].strip()
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180 and isfinite(frp) and frp >= 0):
            continue
        if not confidence or not acq_date or not acq_time.isdigit() or len(acq_time) > 4:
            continue
        acq_time = acq_time.zfill(4)
        try:
            datetime.strptime(f"{acq_date} {acq_time}", "%Y-%m-%d %H%M")
        except ValueError:
            continue
        detections.append({
            "latitude": latitude, "longitude": longitude, "frp": frp,
            "confidence": confidence, "acq_date": acq_date, "acq_time": acq_time,
        })
    return detections


@lru_cache(maxsize=1)
def _load_fires(_cache_interval: int) -> list[dict]:
    global _last_attempt
    _last_attempt = datetime.now(timezone.utc).isoformat()
    key = quote(NASA_FIRMS_MAP_KEY or "", safe="")
    response = httpx.get(f"{AREA_URL}/{key}/VIIRS_NOAA20_NRT/68,6,98,38/2", timeout=8.0)
    response.raise_for_status()
    if not response.text.lstrip("\ufeff").startswith("latitude,longitude,"):
        message = response.text[:300].lower()
        if "map key" in message and ("invalid" in message or "not found" in message):
            raise FIRMSResponseError("invalid_key")
        if "transaction" in message and "limit" in message:
            raise FIRMSResponseError("quota_exhausted")
        raise FIRMSResponseError("invalid_response")
    return parse_firms_csv(response.text)


def filter_fires(detections: list[dict], lat: float, lon: float, radius_km: float) -> list[dict]:
    nearby = []
    for fire in detections:
        distance = haversine_km(lat, lon, fire["latitude"], fire["longitude"])
        if distance <= radius_km:
            nearby.append((distance, fire))
    return [
        {**fire, "distance_km": round(distance, 2)}
        for distance, fire in sorted(nearby, key=lambda pair: pair[0])
    ]


def get_nearby_fires(lat: float, lon: float, radius_km: float = 300) -> list[dict]:
    return get_fire_feed(lat, lon, radius_km)[0]


def get_fire_feed(lat: float, lon: float, radius_km: float = 300) -> tuple[list[dict], bool]:
    global _status, _retry_at
    if not NASA_FIRMS_MAP_KEY:
        return [], False
    with _lock:
        now = monotonic()
        if now < _retry_at:
            return [], False
        try:
            detections = _load_fires(int(now // CACHE_TTL_SECONDS))
        except httpx.HTTPStatusError as error:
            _status = f"http_{error.response.status_code}"
        except httpx.TimeoutException:
            _status = "timeout"
        except httpx.HTTPError:
            _status = "network_error"
        except FIRMSResponseError as error:
            _status = str(error)
        except (ValueError, csv.Error):
            _status = "invalid_response"
        else:
            _status = "available"
        if _status != "available":
            _retry_at = monotonic() + 30
            return [], False
    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(hours=24)
    nearby = filter_fires(detections, lat, lon, radius_km)
    return [
        fire for fire in nearby
        if cutoff <= datetime.strptime(
            fire["acq_date"] + fire["acq_time"], "%Y-%m-%d%H%M"
        ).replace(tzinfo=timezone.utc) <= now_utc
    ], True
