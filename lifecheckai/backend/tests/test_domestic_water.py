from pathlib import Path
import os
import subprocess
import sys
from time import perf_counter

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.main import app
from lifecheckai.backend.app.models.domestic_water import DomesticWaterImpactResponse
from lifecheckai.backend.app.services import maps_service
from lifecheckai.backend.app.services.domestic_water_service import forecast_gate, load_store
from lifecheckai.backend.app.utils.domestic_water_rules import assess_use_cases, drinking, recommended_treatment


@pytest.fixture(scope="module")
def client():
    return TestClient(app)


def test_soft_water_keeps_household_assessments_low():
    values = {"hardness": 45, "iron": 0.1, "tds": 200, "ph": 7.2, "chloride": 90}
    report = assess_use_cases(values)
    assert report.drinking.status == "meets_tested_limits"
    assert report.bathing.hardness_band == "Soft"
    assert report.bathing.status == report.laundry.status == report.appliances.status == "low"


def test_hard_high_iron_water_flags_scaling_stains_and_treatment():
    values = {"hardness": 420, "iron": 1.2, "tds": 250, "ph": 7.1, "chloride": 80}
    report = assess_use_cases(values)
    assert report.bathing.hardness_band == "Severely Hard"
    assert report.appliances.status == report.laundry.status == "high"
    assert any("Severe limescale" in effect for effect in report.appliances.effects)
    assert any("Severe rust staining" in effect for effect in report.laundry.effects)
    treatment = {item.treatment: item.reason for item in recommended_treatment(values)}
    assert "420" in treatment["Whole-House Water Softener"]
    assert "1.2" in treatment["Iron Removal Filter"]


@pytest.mark.parametrize(("parameter", "value"), [("arsenic", 0.05), ("uranium_raw_ug_l", 45), ("e_coli", 1)])
def test_drinking_exceedances_take_priority_over_missing_readings(parameter, value):
    result = drinking({parameter: value})
    assert result.status == "exceeds_limits"
    assert parameter in result.breached_params


@pytest.mark.parametrize(
    ("magnesium", "status"),
    [(30, "permissible_only"), (31, "exceeds_limits"), (None, "insufficient_data")],
)
def test_sulphate_permissible_limit_requires_magnesium_check(magnesium, status):
    values = {"ph": 7, "tds": 200, "sulphate": 300, "magnesium": magnesium}
    assert drinking(values).status == status


def test_sparse_readings_disclose_untested_critical_parameters():
    report = assess_use_cases({"hardness": float("nan")})
    assert report.drinking.status == report.bathing.status == report.laundry.status == report.appliances.status == "insufficient_data"
    assert {
        "Nitrate (absent in CGWB export)", "Fluoride (absent in CGWB export)",
        "E. coli / Total Coliform (not tested in CGWB groundwater)",
    }.issubset(report.drinking.untested_critical_params)


def test_forecast_gates_do_not_extrapolate_failed_benchmarks():
    passing_temporal = {"temporal": {"mae": 1.0, "persistence": {"mae": 2.0}}, "spatial": {"r2": -0.1}}
    assert forecast_gate("alkalinity", passing_temporal, 1)[0] == "persistence_fallback"
    assert forecast_gate("iron", passing_temporal, 15.01)[0] == "insufficient_local_history"
    assert forecast_gate("iron", passing_temporal, None)[0] == "insufficient_local_history"
    assert forecast_gate("iron", passing_temporal, 15)[0] == "lightgbm_1yr"
    assert forecast_gate("hardness", passing_temporal, 1)[0] == "persistence_fallback"
    assert forecast_gate("tds", {}, 1)[0] == "persistence_fallback"


def test_route_withholds_iron_forecast_without_measured_history_within_15_km(client, monkeypatch):
    history = load_store().histories["iron"]
    monkeypatch.setattr(history, "local_history", lambda _: (None, 15.1))
    response = client.get("/api/water/domestic-impact", params={"lat": 28.6139, "lon": 77.2090})
    assert response.status_code == 200
    forecast = response.json()["forecasts"]["iron"]
    assert forecast["forecast_method"] == "insufficient_local_history"
    assert forecast["value"] is None and forecast["p10"] is None and forecast["p90"] is None


@pytest.mark.parametrize(("lat", "lon"), [
    pytest.param(28.6139, 77.2090, id="Delhi"),
    pytest.param(12.9716, 77.5946, id="Bengaluru"),
    pytest.param(26.9124, 75.7873, id="Jaipur"),
    pytest.param(23.1815, 79.9864, id="Jabalpur"),
])
def test_live_domestic_impact(client, lat, lon):
    response = client.get("/api/water/domestic-impact", params={"lat": lat, "lon": lon})
    assert response.status_code == 200, response.text
    result = DomesticWaterImpactResponse.model_validate_json(response.content)
    assert (result.latitude, result.longitude) == (lat, lon)
    assert 0 <= result.nearest_station_km < 25
    assert result.nearest_station_km == result.station.distance_km
    assert result.station.source_type == "groundwater"
    assert result.station.aquifer_pas_name and result.station.aquifer_mas_name
    assert result.hydrogeology.rainfall_use == "seasonal_context_only"
    assert result.forecasts["alkalinity"].forecast_method == "persistence_fallback"
    assert result.forecasts["alkalinity"].value == result.readings["alkalinity"].value
    for name in ("hardness", "tds"):
        forecast = result.forecasts[name]
        assert forecast.forecast_method == "lightgbm_1yr"
        assert 0 <= forecast.p10 <= forecast.p90
        assert len(forecast.shap_drivers) == 3
        assert all("rainfall" not in driver.feature for driver in forecast.shap_drivers)
    if result.nearby_surface_river is not None:
        assert result.nearby_surface_river.source_type == "surface_river"
        assert result.nearby_surface_river.distance_km <= 25
    assert result.readings["e_coli"].value is None


@pytest.mark.parametrize("params", [{"lat": 51.5, "lon": -0.12}, {"lat": 28}, {"lat": 28, "lon": 77, "city": "Delhi"}])
def test_domestic_impact_rejects_invalid_location(client, params):
    assert client.get("/api/water/domestic-impact", params=params).status_code == 422


def test_unknown_city_uses_geocoder_failure_without_default_place(client, monkeypatch):
    response = client.get("/api/water/domestic-impact", params={"city": "XyzNotARealCity999"})
    assert response.status_code == 404
    assert "station" not in response.json()


@pytest.mark.parametrize("city", ["Guwahati", "Gauhati, Assam"])
def test_guwahati_resolves_when_geocoding_providers_are_unavailable(client, monkeypatch, city):
    async def unavailable(*_):
        return None

    maps_service._resolved.clear()
    maps_service._provider_cache.clear()
    monkeypatch.setattr(maps_service, "_request", unavailable)
    response = client.get("/api/water/domestic-impact", params={"city": city})
    assert response.status_code == 200
    report = response.json()
    assert report["resolution_source"] == "offline_capital"
    assert "Guwahati" in report["resolved_place"] and "Assam" in report["resolved_place"]


@pytest.mark.parametrize(("city", "state", "lat", "lon"), [
    ("Gwalior", "Madhya Pradesh", 26.2183, 78.1828),
    ("Ujjain", "Madhya Pradesh", 23.1765, 75.7885),
    ("Gorakhpur", "Uttar Pradesh", 26.7606, 83.3732),
    ("Varanasi", "Uttar Pradesh", 25.3176, 82.9739),
    ("Kochi", "Kerala", 9.93988, 76.26022),
    ("Guwahati", "Assam", 26.1445, 91.7362),
    ("Leh", "Ladakh", 34.1667, 77.5833),
])
def test_keyless_pan_india_water_coverage(client, monkeypatch, city, state, lat, lon):
    maps_service._resolved.clear()
    maps_service._provider_cache.clear()

    async def request(*_):
        if city == "Leh":
            return None
        return {"results": [{
            "name": city, "latitude": lat, "longitude": lon, "admin1": state, "country_code": "IN",
        }]}

    monkeypatch.setattr(maps_service, "_request", request)
    response = client.get("/api/water/domestic-impact", params={"city": city})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["city"] == city and state in result["resolved_place"]
    assert (result["latitude"], result["longitude"]) == (lat, lon)
    assert result["resolution_source"] == ("offline_capital" if city == "Leh" else "open_meteo")
    if city == "Leh":
        assert result["coverage_mode"] == "nearest_regional_fallback"
        assert result["station"]["station_name"] in result["coverage_advisory"]
        assert result["nearest_station_km"] > 25
    for name, reading in result["readings"].items():
        assert reading["source_station_count"] == len(reading["source_station_distances_km"])
        if name == "iron":
            assert all(km <= 15 for km in reading["source_station_distances_km"])


def test_cached_water_request_finishes_under_ten_ms(client, monkeypatch):
    from lifecheckai.backend.app import main

    monkeypatch.setattr(main, "ENABLE_SCHEDULER", False)
    params = {"lat": 26.2183, "lon": 78.1828}
    with client as connected:
        first = connected.get("/api/water/domestic-impact", params=params)
        elapsed = []
        for _ in range(5):
            start = perf_counter()
            repeat = connected.get("/api/water/domestic-impact", params=params)
            elapsed.append(perf_counter() - start)
            assert repeat.json() == first.json()
        assert sorted(elapsed)[2] < 0.01


def test_lazy_startup_fits_worker_memory_budget():
    code = """
import asyncio
import sys
from lifecheckai.backend.app.main import app, lifespan
from lifecheckai.backend.app.services.domestic_water_service import load_store
from lifecheckai.backend.app.services.maps_service import warm_gazetteer, warm_postcodes

async def _boot():
    async with lifespan(app):
        pass

asyncio.run(_boot())
assert load_store.cache_info().currsize == 0
assert warm_gazetteer.cache_info().currsize == 0
assert warm_postcodes.cache_info().currsize == 0
if sys.platform == 'win32':
    import ctypes as ct
    from ctypes.wintypes import HANDLE
    class Counters(ct.Structure):
        _fields_ = [('size', ct.c_ulong), ('faults', ct.c_ulong), ('memory', ct.c_size_t * 8)]
    kernel = ct.WinDLL('kernel32', use_last_error=True)
    kernel.GetCurrentProcess.restype = HANDLE
    counters = Counters()
    counters.size = ct.sizeof(counters)
    assert kernel.K32GetProcessMemoryInfo(HANDLE(kernel.GetCurrentProcess()), ct.byref(counters), counters.size)
    peak_bytes = counters.memory[0]
elif sys.platform == 'linux':
    import resource
    with open('/proc/self/status') as status:
        peak_bytes = next(int(line.split()[1]) * 1024 for line in status if line.startswith('VmHWM:'))
    print('Linux worker VmHWM MiB', peak_bytes / 1024**2,
          'ru_maxrss including pre-exec memory MiB', resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024)
    assert peak_bytes > 0
else:
    import resource
    peak_bytes = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if sys.platform == 'darwin' else 1024)
print(peak_bytes / 1024 ** 2)
"""
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=45,
                            env={**os.environ, "AUTO_TRAIN_ON_STARTUP": "false"})
    assert result.returncode == 0, result.stderr
    print(result.stdout)
    assert float(result.stdout.splitlines()[-1]) < 420
