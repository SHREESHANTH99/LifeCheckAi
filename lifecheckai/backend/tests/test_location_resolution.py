from pathlib import Path
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.routes import safety
from lifecheckai.backend.app.services import maps_service


@pytest.fixture(autouse=True)
def clear_geocoding_cache():
    maps_service._get_coordinates_cached.cache_clear()
    yield
    maps_service._get_coordinates_cached.cache_clear()


def test_unknown_without_provider_never_resolves_to_unrelated_coordinates(monkeypatch):
    monkeypatch.setattr(maps_service, "GOOGLE_API_KEY", "")
    monkeypatch.setattr(safety, "get_city_data", lambda _: None)
    monkeypatch.setattr(safety, "get_weather", lambda *_: pytest.fail("unresolved coordinates reached weather"))
    monkeypatch.setattr(safety, "save_city_data", lambda *_: pytest.fail("failed lookup was cached"))
    assert maps_service._mock_payload("Unfindable City") is None
    with pytest.raises(HTTPException) as failure:
        safety.get_city_safety_snapshot("Unfindable City")
    assert failure.value.status_code == 503
    assert maps_service.get_coordinates("new DELHI")["geocoding"]["source"] == "city_catalog"


def test_timeout_and_no_match_are_distinct_and_do_not_poison_cache(monkeypatch):
    monkeypatch.setattr(maps_service, "GOOGLE_API_KEY", "fixture-key")
    fixture = {
        "status": "OK",
        "results": [{
            "formatted_address": "Jaipur, Rajasthan, India",
            "geometry": {"location": {"lat": 26.9, "lng": 75.8}},
            "address_components": [
                {"types": ["locality"], "long_name": "Jaipur"},
                {"types": ["country"], "short_name": "IN"},
            ],
        }],
    }
    responses = iter([None, {"status": "ZERO_RESULTS"}, fixture])
    monkeypatch.setattr(maps_service, "_request_geocode", lambda _: next(responses))
    with pytest.raises(maps_service.LocationLookupUnavailable):
        maps_service.get_coordinates("jaipur")
    assert maps_service.get_coordinates("jaipur") is None
    assert maps_service.get_coordinates("jaipur")["city"] == "Jaipur"
    assert maps_service.get_coordinates("Jaipur")["city"] == "Jaipur"


def test_reverse_lookup_refuses_outside_service_area(monkeypatch):
    monkeypatch.setattr(maps_service, "GOOGLE_API_KEY", "")
    assert maps_service.get_place_from_coordinates(51.5, -0.12) is None
    assert maps_service.get_place_from_coordinates(28.61, 77.21)["city"] == "Delhi"


def test_presence_uses_city_center_and_sanitizes_legacy_coordinates(monkeypatch):
    from lifecheckai.backend.app.routes import realtime

    center = maps_service._mock_payload("Delhi")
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
