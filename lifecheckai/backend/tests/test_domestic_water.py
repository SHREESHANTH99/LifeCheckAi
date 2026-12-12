from pathlib import Path
import sys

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
    monkeypatch.setattr(maps_service, "GOOGLE_API_KEY", "")
    response = client.get("/api/water/domestic-impact", params={"city": "XyzNotARealCity999"})
    assert response.status_code in (404, 503)
    assert "station" not in response.json()


def test_keyless_city_lookup_preserves_requested_location(client, monkeypatch):
    monkeypatch.setattr(maps_service, "GOOGLE_API_KEY", "")
    response = client.get("/api/water/domestic-impact", params={"city": "Delhi"})
    assert response.status_code == 200
    assert response.json()["city"] == "Delhi"
