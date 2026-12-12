import csv
from functools import lru_cache
from io import StringIO
from math import isfinite
from time import monotonic
from urllib.parse import quote

import httpx

from lifecheckai.backend.app.config import NASA_FIRMS_MAP_KEY
from lifecheckai.backend.app.utils.rules import haversine_km

AREA_URL = "https://firms.modaps.eosdis.nasa.gov/api/area/csv"
CACHE_TTL_SECONDS = 30 * 60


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
        detections.append({
            "latitude": latitude, "longitude": longitude, "frp": frp,
            "confidence": confidence, "acq_date": acq_date, "acq_time": acq_time.zfill(4),
        })
    return detections


@lru_cache(maxsize=1)
def _load_fires(_cache_interval: int) -> list[dict]:
    key = quote(NASA_FIRMS_MAP_KEY or "", safe="")
    response = httpx.get(f"{AREA_URL}/{key}/VIIRS_NOAA20_NRT/68,6,98,37/1", timeout=10.0)
    response.raise_for_status()
    if not response.text.lstrip("\ufeff").startswith("latitude,longitude,"):
        raise ValueError("Invalid FIRMS response")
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
    if not NASA_FIRMS_MAP_KEY:
        return [], False
    try:
        detections = _load_fires(int(monotonic() // CACHE_TTL_SECONDS))
    except (httpx.HTTPError, ValueError, csv.Error):
        return [], False
    return filter_fires(detections, lat, lon, radius_km), True
