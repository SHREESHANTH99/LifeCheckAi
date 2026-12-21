from lifecheckai.backend.app.services.open_meteo_service import get_open_meteo_weather


def get_weather(lat: float, lon: float) -> dict | None:
    return get_open_meteo_weather(lat, lon)
