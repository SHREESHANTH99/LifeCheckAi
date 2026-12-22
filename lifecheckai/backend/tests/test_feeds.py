import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest
import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.services import (
    air_service,
    firms_service,
    open_meteo_service,
    openaq_service,
    sachet_service,
    weather_service,
)


@pytest.mark.parametrize(
    ("concentration", "index"),
    [
        (0, 0), (30, 50), (31, 51), (45, 75), (60, 100), (61, 101),
        (90, 200), (91, 201), (120, 300), (121, 301), (250, 400), (251, 401), (900, 500),
        (None, None), (-1, None), (float("nan"), None),
    ],
)
def test_pm25_to_cpcb_naqi(concentration, index):
    assert open_meteo_service.pm_to_naqi(concentration) == index


def test_pm10_to_cpcb_naqi_and_dominant_pollutant():
    assert open_meteo_service.pm_to_naqi(430, "pm10") == 400
    assert open_meteo_service.pm_to_naqi(431, "pm10") == 401
    result = open_meteo_service.particulate_air_quality({"pm2_5": 30, "pm10": 350}, "open_meteo")
    assert (result["aqi"], result["category"], result["dominant_pollutant"]) == (300, "Poor", "pm10")


def test_daytime_window_excludes_past_missing_and_nonconsecutive_hours():
    hours = [
        {"time": f"2026-12-11T{hour:02}:00", "risk_score": risk, "verdict": "CAUTION"}
        for hour, risk in [(5, 0), (6, 0), (7, 0), (8, None), (9, 15), (10, 15), (18, 0), (20, 0)]
    ]
    assert open_meteo_service.select_safe_activity_window(hours, datetime(2026, 12, 11, 6, 15)) == {
        "start": "2026-12-11T09:00", "end": "2026-12-11T11:00", "risk_score": 15, "verdict": "CAUTION",
    }


def test_forecast_joins_weather_and_air_and_uses_heat_and_uv(monkeypatch):
    timestamps = [f"2026-12-11T{hour:02}:00" for hour in range(6, 11)]
    weather = {
        "timezone": "Asia/Kolkata",
        "current": {"time": "2026-12-11T05:45"},
        "hourly": {
            "time": timestamps,
            "temperature_2m": [25] * 5,
            "apparent_temperature": [39, 39, 26, 26, 26],
            "weather_code": [0] * 5,
            "uv_index": [1, 1, 1, 1, 10],
        },
    }
    air = {
        "hourly": {"time": timestamps[1:], "pm2_5": [10, 30, 30, 30], "pm10": [10, 20, 20, 20]},
    }
    payloads = {open_meteo_service.WEATHER_URL: weather, open_meteo_service.AIR_URL: air}
    monkeypatch.setattr(open_meteo_service, "_load", lambda url, *_: payloads[url])
    result = open_meteo_service.get_forecast(28.6, 77.2)
    assert result["hours"][0]["aqi"] is None
    assert result["hours"][2]["aqi"] == 50
    assert result["safe_activity_window"]["start"] == "2026-12-11T08:00"
    assert result["safe_activity_window"]["end"] == "2026-12-11T10:00"


def test_open_meteo_reuses_current_and_hourly_response(monkeypatch):
    calls = []

    def fetch(url, *, params, timeout):
        calls.append(url)
        assert params["forecast_hours"] == 48
        assert params["timezone"] == "auto"
        assert "uv_index" in params["current"].split(",")
        assert "uv_index" in params["hourly"].split(",")
        assert timeout == 10
        return httpx.Response(200, request=httpx.Request("GET", url), json={
            "current": {"temperature_2m": 24, "uv_index": 4, "weather_code": 0},
            "hourly": {"time": ["2026-12-11T06:00"]},
        })

    monkeypatch.setattr(open_meteo_service.httpx, "get", fetch)
    monkeypatch.setattr(open_meteo_service, "monotonic", lambda: 0)
    first = open_meteo_service.get_open_meteo_weather(28.6, 77.2)
    assert first["source"] == "open_meteo"
    assert first["uv_index"] == 4
    assert open_meteo_service.get_open_meteo_weather(28.6, 77.2) == first
    assert calls == [open_meteo_service.WEATHER_URL]


@pytest.mark.parametrize(("status", "expected_attempts"), [(502, 2), (400, 1)])
def test_open_meteo_retries_transient_forecast_errors(monkeypatch, status, expected_attempts):
    request = httpx.Request("GET", open_meteo_service.WEATHER_URL)
    payload = {"hourly": {"time": ["2026-12-11T06:00"]}}
    attempts = []

    def fetch(*args):
        attempts.append(args)
        if len(attempts) == 1:
            response = httpx.Response(status, request=request)
            response.raise_for_status()
        return payload

    monkeypatch.setattr(open_meteo_service, "_fetch", fetch)
    result = open_meteo_service._load(open_meteo_service.WEATHER_URL, 26.2183, 78.1828)
    assert len(attempts) == expected_attempts
    assert result == (payload if expected_attempts == 2 else None)


def test_air_prefers_ground_station_and_weather_uses_open_meteo(monkeypatch):
    monkeypatch.setattr(air_service, "get_openaq_air", lambda *_: {"source": "openaq_v3"})
    monkeypatch.setattr(air_service, "get_open_meteo_air", lambda *_: {"source": "open_meteo"})
    monkeypatch.setattr(weather_service, "get_open_meteo_weather", lambda *_: {"source": "open_meteo"})

    assert air_service.get_air_quality(28.6, 77.2)["source"] == "openaq_v3"
    monkeypatch.setattr(air_service, "get_openaq_air", lambda *_: None)
    modeled = air_service.get_air_quality(28.6, 77.2)
    assert modeled["source"] == "open_meteo"
    assert modeled["provenance"] == air_service.CAMS_PROVENANCE
    assert weather_service.get_weather(28.6, 77.2)["source"] == "open_meteo"


def test_map_aqi_keeps_other_cities_when_one_provider_call_fails(monkeypatch):
    import asyncio

    from lifecheckai.backend.app.routes import safety

    def current_batch(points):
        return {point: {"aqi": 60, "source": "open_meteo"} for point in points if point != safety.MAP_CITIES["Delhi"]}

    def failed_model(*_):
        raise TimeoutError

    monkeypatch.setattr(air_service, "_air_cache", air_service.TTLCache(256, 300))
    monkeypatch.setattr(air_service, "OPENAQ_API_KEY", "")
    monkeypatch.setattr(air_service, "get_open_meteo_air_batch", current_batch)
    monkeypatch.setattr(air_service, "get_open_meteo_air", failed_model)
    rows = asyncio.run(safety.map_city_aqi())["cities"]
    assert {row["city"] for row in rows} == set(safety.MAP_CITIES)
    for row in rows:
        if row["city"] == "Delhi":
            assert row["air"].aqi is None
        else:
            assert row["air"].aqi == 60
            assert row["air"].provenance == air_service.CAMS_PROVENANCE


def test_openaq_joins_latest_to_sensors_and_selects_nearest_fresh_station(monkeypatch):
    monkeypatch.setattr(openaq_service, "OPENAQ_API_KEY", "mock")
    now = datetime.now(timezone.utc)
    stations = [
        {"id": identifier, "name": f"Station {identifier}", "distance": distance, "sensors": [
            {"id": 11, "parameter": {"name": "pm25", "units": "µg/m³"}},
            {"id": 12, "parameter": {"name": "pm10", "units": "µg/m³"}},
        ]}
        for identifier, distance in [(3, 9000), (1, 1000), (2, 5000)]
    ]
    routes = []

    def respond(request):
        routes.append(request.url.path)
        assert request.headers["X-API-Key"] == "mock"
        if request.url.path == "/v3/locations":
            assert request.url.params["radius"] == "25000"
            return httpx.Response(200, json={"results": stations})
        observed = now - timedelta(days=2) if request.url.path.endswith("/1/latest") else now
        return httpx.Response(200, json={"results": [
            {"sensorsId": 11, "datetime": {"utc": observed.isoformat()}, "value": 45},
            {"sensorsId": 12, "datetime": {"utc": observed.isoformat()}, "value": 100},
        ]})

    client = httpx.Client
    monkeypatch.setattr(openaq_service.httpx, "Client", lambda **kwargs: client(
        transport=httpx.MockTransport(respond), **kwargs
    ))
    result = openaq_service.get_openaq_air(28.6, 77.2)
    assert routes == ["/v3/locations", "/v3/locations/1/latest", "/v3/locations/2/latest"]
    assert result["source"] == "openaq_v3"
    assert result["station_name"] == "Station 2"
    assert result["station_distance_km"] == 5
    assert result["aqi"] == 100


def test_sachet_parses_rss_and_namespaced_cap():
    xml = """<rss xmlns:cap="urn:oasis:names:tc:emergency:cap:1.2"><channel>
      <item><guid>one</guid><title>Dense fog</title><description>&lt;b&gt;Poor visibility&lt;/b&gt;</description>
      <pubDate>Fri, 11 Dec 2026 07:00:00 GMT</pubDate></item>
      <item><cap:alert><cap:identifier>two</cap:identifier><cap:status>Actual</cap:status>
        <cap:sent>2026-12-11T14:00:00+05:30</cap:sent><cap:info>
        <cap:headline>Severe thunderstorm</cap:headline><cap:severity>Severe</cap:severity>
        <cap:expires>2026-12-11T17:00:00+05:30</cap:expires>
        <cap:instruction>Stay indoors.</cap:instruction>
        <cap:area><cap:areaDesc>Delhi</cap:areaDesc></cap:area>
        </cap:info></cap:alert></item>
      <item><title>Expired</title><cap:expires>2026-12-11T07:00:00Z</cap:expires></item>
    </channel></rss>"""
    alerts = sachet_service.parse_sachet_xml(xml, now=datetime(2026, 12, 11, 9, tzinfo=timezone.utc))
    assert [(alert["id"], alert["level"], alert["source"]) for alert in alerts] == [
        ("one", "watch", "NDMA SACHET"), ("two", "high", "NDMA SACHET"),
    ]
    assert alerts[0]["message"] == "Poor visibility"
    assert alerts[1]["city"] == "Delhi"
    assert alerts[1]["timestamp"] == "2026-12-11T08:30:00+00:00"
    assert alerts[1]["message"] == "Severe thunderstorm Stay indoors."


def test_sachet_caches_imd_fallback(monkeypatch):
    primary = "https://sachet.example/rss.xml"
    monkeypatch.setattr(sachet_service, "SACHET_RSS_URL", primary)
    monkeypatch.setattr(sachet_service, "monotonic", lambda: 0)
    calls = []

    def fetch(url, **kwargs):
        calls.append(url)
        request = httpx.Request("GET", url)
        if url == primary:
            return httpx.Response(503, request=request)
        return httpx.Response(200, request=request, content=b"<rss><channel><item><title>Fog</title></item></channel></rss>")

    monkeypatch.setattr(sachet_service.httpx, "get", fetch)
    assert sachet_service.get_sachet_alerts()[0]["title"] == "Fog"
    alerts, fetched_at = sachet_service.get_sachet_feed()
    assert alerts[0]["source"] == "IMD"
    assert fetched_at
    assert calls == [primary, sachet_service.IMD_RSS_URL]


def test_firms_parses_and_filters_detections():
    content = """latitude,longitude,frp,confidence,acq_date,acq_time
28.6139,77.209,25.5,h,2026-12-11,630
29.6139,77.209,10,n,2026-12-11,0631
19.076,72.8777,20,n,2026-12-11,0632
bad,77,10,h,2026-12-11,0700
"""
    detections = firms_service.parse_firms_csv(content)
    assert len(detections) == 3
    assert detections[0]["acq_time"] == "0630"
    nearby = firms_service.filter_fires(detections, 28.6139, 77.209, 120)
    assert [detection["frp"] for detection in nearby] == [25.5, 10]
    assert nearby[0]["distance_km"] == 0
    assert nearby[1]["distance_km"] == pytest.approx(111.2, abs=0.1)
    assert len(firms_service.filter_fires(detections, 28.6139, 77.209, 100)) == 1


def test_firms_missing_key_skips_network(monkeypatch):
    monkeypatch.setattr(firms_service, "NASA_FIRMS_MAP_KEY", None)
    monkeypatch.setattr(firms_service, "_load_fires", lambda *_: pytest.fail("Unexpected network request"))
    assert firms_service.get_nearby_fires(28.6, 77.2) == []


@pytest.mark.parametrize(("body", "status", "available"), [
    ("latitude,longitude,frp,confidence,acq_date,acq_time\n", "available", True),
    ("Invalid MAP KEY", "invalid_key", False),
])
def test_firms_distinguishes_empty_success_and_auth_failure(monkeypatch, body, status, available):
    monkeypatch.setattr(firms_service, "NASA_FIRMS_MAP_KEY", "fixture")
    monkeypatch.setattr(firms_service, "_retry_at", 0)
    firms_service._load_fires.cache_clear()
    monkeypatch.setattr(firms_service.httpx, "get", lambda url, **_: httpx.Response(
        200, request=httpx.Request("GET", url), text=body,
    ))
    try:
        assert firms_service.get_fire_feed(28.6, 77.2) == ([], available)
        assert firms_service.firms_status()["status"] == status
    finally:
        firms_service._load_fires.cache_clear()
