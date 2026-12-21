import asyncio
from datetime import datetime, timezone
from threading import Lock

from ..config import OPENAQ_API_KEY
from ..utils.ttl_cache import TTLCache
from .open_meteo_service import get_open_meteo_air, get_open_meteo_air_batch
from .openaq_service import get_openaq_air

CAMS_PROVENANCE = (
    "Nearest ground station unavailable; using Open-Meteo CAMS regional model estimate for this location"
)
_air_cache = TTLCache(256, 300)
_status_lock = Lock()
_last_air_status: dict = {}


def air_provider_status() -> dict:
    with _status_lock:
        return {"openaq_configured": bool(OPENAQ_API_KEY), **_last_air_status}


def _modeled_air(lat: float, lon: float) -> dict | None:
    estimate = get_open_meteo_air(lat, lon)
    return {**estimate, "provenance": CAMS_PROVENANCE} if estimate is not None else None


def _cache_reading(key: tuple[float, float], result: dict | None) -> dict | None:
    with _status_lock:
        _last_air_status.update(
            source=result.get("source") if result else None,
            available=bool(result and result.get("aqi") is not None),
            checked_at=datetime.now(timezone.utc).isoformat(),
        )
    if result and result.get("aqi") is not None:
        _air_cache.put(key, result)
    return result


def get_air_quality(lat: float, lon: float) -> dict | None:
    key = (lat, lon)
    if (cached := _air_cache.get(key)) is not None:
        return cached
    observed = get_openaq_air(lat, lon)
    if observed is not None:
        return _cache_reading(key, observed)
    return _cache_reading(key, _modeled_air(lat, lon))


async def get_map_air_quality(points: list[tuple[float, float]]) -> list[dict | BaseException | None]:
    cached = {point: _air_cache.get(point) for point in points}
    missing = [point for point in points if cached[point] is None]
    if not missing:
        return [cached[point] for point in points]
    model = asyncio.create_task(asyncio.to_thread(get_open_meteo_air_batch, missing))

    async def reading(point: tuple[float, float]) -> dict | None:
        if cached[point] is not None:
            return cached[point]
        if OPENAQ_API_KEY:
            try:
                observed = await asyncio.wait_for(asyncio.to_thread(get_openaq_air, *point), timeout=2.0)
            except TimeoutError:
                observed = None
            if observed is not None:
                return _cache_reading(point, observed)
        estimates = await asyncio.shield(model)
        if point in estimates:
            return _cache_reading(point, {**estimates[point], "provenance": CAMS_PROVENANCE})
        return _cache_reading(point, await asyncio.to_thread(_modeled_air, *point))

    try:
        return await asyncio.gather(*(asyncio.wait_for(reading(point), timeout=3.5) for point in points),
                                    return_exceptions=True)
    finally:
        if not model.done():
            model.cancel()
        await asyncio.gather(model, return_exceptions=True)
