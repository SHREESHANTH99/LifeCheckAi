from datetime import datetime, timezone

import requests

from lifecheckai.backend.app.config import GOOGLE_API_KEY
from lifecheckai.backend.app.services.open_meteo_service import get_open_meteo_weather

WEATHER_URL = "https://weather.googleapis.com/v1/currentConditions:lookup"

def _google_weather(lat: float, lon: float) -> dict | None:
    if not GOOGLE_API_KEY:
        return None

    params = {
        "location.latitude": lat,
        "location.longitude": lon,
        "key": GOOGLE_API_KEY
    }

    try:
        res = requests.get(WEATHER_URL, params=params, timeout=6)
        res.raise_for_status()
        data = res.json()

        # Extract safely with fallbacks
        temp_data = data.get("temperature", {})
        feels_like_data = data.get("feelsLikeTemperature", {})
        wind_data = data.get("wind", {})
        condition = data.get("weatherCondition", {})
        if temp_data.get("degrees") is None:
            return None

        return {
            "temp": temp_data.get("degrees"),
            "feels_like": feels_like_data.get("degrees"),
            "humidity": data.get("relativeHumidity"),
            "condition": condition.get("description", {}).get("text", "Unknown"),
            "condition_type": condition.get("type", "UNKNOWN"),
            "wind_speed": wind_data.get("speed", {}).get("value"),
            "wind_direction": wind_data.get("direction", {}).get("degrees"),
            "uv_index": data.get("uvIndex"),
            "is_daytime": data.get("isDaytime", True),
            "source": "google",
            "observed_at": data.get("currentTime"),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }

    except (requests.RequestException, ValueError, TypeError, AttributeError):
        return None


def get_weather(lat: float, lon: float) -> dict | None:
    return _google_weather(lat, lon) or get_open_meteo_weather(lat, lon)
