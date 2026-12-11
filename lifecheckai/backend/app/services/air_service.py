from datetime import datetime, timezone

import requests

from lifecheckai.backend.app.config import GOOGLE_API_KEY
from lifecheckai.backend.app.services.open_meteo_service import get_open_meteo_air
from lifecheckai.backend.app.services.openaq_service import get_openaq_air
from lifecheckai.backend.app.utils.rules import air_safety

AIR_QUALITY_URL = "https://airquality.googleapis.com/v1/currentConditions:lookup"


def _google_air_quality(lat: float, lon: float) -> dict | None:
    if not GOOGLE_API_KEY:
        return None

    payload = {
        "location": {"latitude": lat, "longitude": lon},
        "universalAqi": False,
        "extraComputations": ["LOCAL_AQI", "POLLUTANT_CONCENTRATION"],
    }
    try:
        response = requests.post(AIR_QUALITY_URL, json=payload, params={"key": GOOGLE_API_KEY}, timeout=6)
        response.raise_for_status()
        data = response.json()
        index = next((item for item in data.get("indexes", []) if item.get("code") == "ind_cpcb"), {})
        aqi = index.get("aqi")
        if not isinstance(aqi, int) or not 0 <= aqi <= 500:
            return None

        return {
            "aqi": aqi,
            "category": air_safety(aqi)["level"],
            "dominant_pollutant": index.get("dominantPollutant", "Unknown"),
            "pollutants": {
                pollutant["code"]: pollutant.get("concentration") or {}
                for pollutant in data.get("pollutants", [])
                if pollutant.get("code")
            },
            "source": "google",
            "aqi_basis": "ind_cpcb",
            "observed_at": data.get("dateTime"),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }
    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return None


def get_air_quality(lat: float, lon: float) -> dict | None:
    return _google_air_quality(lat, lon) or get_openaq_air(lat, lon) or get_open_meteo_air(lat, lon)
