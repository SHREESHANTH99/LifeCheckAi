from datetime import datetime, timezone
from threading import RLock

from lifecheckai.backend.app.services.redis_service import state_store

_lock = RLock()


def record_aqi(city: str, aqi: int | None) -> list[int]:
    if aqi is not None:
        state_store.append("aqi:" + city.lower(), int(aqi), 12)
    return get_aqi_history(city)


def get_aqi_history(city: str) -> list[int]:
    return state_store.history("aqi:" + city.lower(), 12)


def record_alerts(city: str, alerts: list[dict]) -> None:
    key = "active-alerts:" + city.lower()
    timestamp = datetime.now(timezone.utc).isoformat()
    with _lock:
        before = {tuple(item) for item in state_store.get(key) or []}
        active = []
        for alert in alerts:
            identity = (alert.get("type", "general"), alert.get("level", "info"), alert.get("message", ""))
            active.append(identity)
            if identity not in before:
                state_store.append("alerts", {**alert, "city": city, "timestamp": timestamp}, 200)
        state_store.put(key, active, 600)


def get_alert_history(limit: int = 40) -> list[dict]:
    return list(reversed(state_store.history("alerts", limit)))


def record_snapshot(city: str, snapshot: dict) -> None:
    air = snapshot.get("air") or {}
    weather = snapshot.get("weather") or {}
    water = snapshot.get("water") or {}
    overall = snapshot.get("overall") or {}
    state_store.append("history:" + city.lower(), {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "aqi": air.get("aqi"),
        "temperature": weather.get("temp"),
        "water_tds": water.get("latest_tds") or water.get("avg_tds"),
        "composite_score": snapshot.get("composite_score"),
        "status": overall.get("verdict"),
    }, 240)


def get_snapshot_history(cities: list[str], limit: int = 60) -> dict[str, list[dict]]:
    return {city: state_store.history("history:" + city.lower(), limit) for city in cities}
