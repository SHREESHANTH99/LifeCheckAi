import asyncio

import httpx
import pytest
from fastapi import HTTPException

from lifecheckai.backend.app.routes import safety
from lifecheckai.backend.app.services import maps_service


@pytest.fixture(autouse=True)
def isolation(monkeypatch):
    maps_service._resolved.clear()
    maps_service._provider_cache.clear()
    monkeypatch.setattr(maps_service, "GOOGLE_MAPS_API_KEY", "")
    yield
    maps_service._resolved.clear()
    maps_service._provider_cache.clear()


def test_unknown_never_reaches_environment_feeds(monkeypatch):
    monkeypatch.setattr(safety, "get_weather", lambda *_: pytest.fail("unresolved coordinates reached weather"))
    with pytest.raises(HTTPException) as failure:
        safety.get_city_safety_snapshot("XyzNotARealCity999")
    assert failure.value.status_code == 404


def test_google_denial_falls_through_to_open_meteo_and_caches_pin(monkeypatch):
    requests = []
    monkeypatch.setattr(maps_service, "GOOGLE_MAPS_API_KEY", "fixture-key")

    async def request(_, url, params):
        requests.append(url)
        if url == maps_service.GOOGLE_URL:
            return {"status": "REQUEST_DENIED"}
        assert params == {"name": "110001", "count": 10, "language": "en", "format": "json", "countryCode": "IN"}
        return {"results": [
            {"name": "New Delhi", "latitude": 28.63, "longitude": 77.22, "admin1": "Delhi", "country_code": "IN"},
            {"name": "Dhaka", "latitude": 23.8, "longitude": 90.4, "population": 1000000, "country_code": "BD"},
        ]}

    monkeypatch.setattr(maps_service, "_request", request)
    match = maps_service.get_coordinates("110001")
    assert match["city"] == "New Delhi"
    assert match["resolution_source"] == "open_meteo"
    assert match["geocoding"]["match"] == "postal_code"
    assert maps_service.get_coordinates("110001") == match
    assert requests == [maps_service.GOOGLE_URL, maps_service.OPEN_METEO_URL]


@pytest.mark.parametrize(("query", "name"), [("Goralhpur", "Gorakhpur"), ("Gwalor", "Gwalior")])
def test_offline_typo_recovery(monkeypatch, query, name):
    async def unavailable(*_):
        return None

    monkeypatch.setattr(maps_service, "_request", unavailable)
    place = maps_service.get_coordinates(query)
    assert place["city"] == name
    assert place["resolution_source"] == "cgwb_gazetteer"


def test_coordinate_input_bypasses_network(monkeypatch):
    async def unexpected(*_):
        pytest.fail("coordinate input reached geocoding provider")

    monkeypatch.setattr(maps_service, "_request", unexpected)
    place = maps_service.get_coordinates(" 28.61 , 77.21 ")
    assert (place["lat"], place["lon"], place["resolution_source"]) == (28.61, 77.21, "coordinate_input")
    assert maps_service.get_coordinates("51.5, -0.12") is None


def test_autocomplete_merges_provider_with_cgwb_prefix(monkeypatch):
    async def request(*_):
        return {"results": [
            {"name": "Gwalior", "latitude": 26.2, "longitude": 78.2, "admin1": "Madhya Pradesh",
             "admin2": "Gwalior", "country_code": "IN"},
        ]}

    monkeypatch.setattr(maps_service, "_request", request)
    asyncio.run(maps_service._remote_suggestions("Gwa"))
    results = asyncio.run(maps_service.suggest_locations("Gwa"))
    assert results[0]["city"] == "Gwalior"
    assert results[0]["resolution_source"] == "open_meteo"
    assert sum(row["city"] == "Gwalior" and row["district"] == "Gwalior" for row in results) == 1
    assert any(row["resolution_source"] == "cgwb_gazetteer" for row in results)


def test_postal_prefix_and_exact_pin_work_offline(monkeypatch):
    async def unavailable(*_):
        return None

    monkeypatch.setattr(maps_service, "_request", unavailable)
    place = maps_service.get_coordinates("110001")
    assert place["resolution_source"] == "india_post"
    assert place["postal_code"] == "110001"
    assert 28.59 < place["lat"] < 28.66 and 77.19 < place["lon"] < 77.25
    results = asyncio.run(maps_service.suggest_locations("11000"))
    assert any(row["postal_code"] == "110001" for row in results)
    assert maps_service.get_coordinates("999999") is None


def test_presence_uses_city_center_and_sanitizes_legacy_coordinates(monkeypatch):
    from lifecheckai.backend.app.routes import realtime

    center = maps_service.public_city_center("Delhi")
    stored = {}
    monkeypatch.setattr(realtime.state_store, "get", stored.get)
    monkeypatch.setattr(realtime.state_store, "put", lambda key, value, _: stored.update({key: value}))
    monkeypatch.setattr(realtime.state_store, "append", lambda *_: None)
    payload = realtime.PresencePayload.model_validate({
        "sessionId": "fixture", "city": "Delhi", "lat": 28.612345, "lon": 77.212345,
    })

    assert realtime.post_presence(payload) == {"ok": True}
    assert stored["presence:fixture"]["lat"] == center["lat"]
    assert stored["presence:fixture"]["lon"] == center["lon"]

    monkeypatch.setattr(realtime.state_store, "items", lambda _: [
        {"city": "Private location", "lat": 28.612345, "lon": 77.212345},
    ])
    assert realtime.get_presence() == [{"city": "Private location", "lat": None, "lon": None}]
