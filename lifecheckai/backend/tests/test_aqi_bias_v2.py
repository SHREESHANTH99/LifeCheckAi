from datetime import datetime, timezone
from math import isfinite
from pathlib import Path
import sys

import httpx
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.services import open_meteo_service
from lifecheckai.backend.scripts import train_aqi_bias_model


def _synthetic_pan_india_frame() -> pd.DataFrame:
    hours = pd.date_range("2026-01-01", periods=60, freq="h", tz="UTC")
    cities = [
        ("Delhi", 28.61, 77.21, 25.0),
        ("Mumbai", 19.08, 72.88, 12.0),
        ("Bengaluru", 12.97, 77.59, 8.0),
        ("Kolkata", 22.57, 88.36, 18.0),
        ("Jaipur", 26.91, 75.79, 20.0),
    ]
    rows = []
    for hour in hours:
        for city, lat, lon, bias in cities:
            blh = 150.0 if hour.hour < 6 else 900.0
            raw_pm25 = 40.0 + (20.0 if blh < 300 else 0.0)
            actual = raw_pm25 + bias + (15.0 if blh < 300 else 0.0)
            rows.append({
                "time": hour,
                "city": city,
                "latitude": lat,
                "longitude": lon,
                "actual_pm25": actual,
                "pm2_5": raw_pm25,
                "pm10": raw_pm25 * 1.8,
                "nitrogen_dioxide": 18.0,
                "ozone": 30.0,
                "sulphur_dioxide": 9.0,
                "carbon_monoxide": 550.0,
                "dust": 12.0,
                "aerosol_optical_depth": 0.45,
                "temperature_2m": 20.0,
                "relative_humidity_2m": 65.0,
                "wind_speed_10m": 4.0,
                "wind_direction_10m": 90.0,
                "boundary_layer_height": blh,
                "surface_pressure": 992.0,
            })
    return pd.DataFrame(rows)


def test_build_feature_frame_computes_physics_and_handles_missing_optional():
    frame = _synthetic_pan_india_frame().iloc[:4].copy()
    frame.loc[0, "boundary_layer_height"] = np.nan
    built = train_aqi_bias_model.build_feature_frame(frame)
    for col in train_aqi_bias_model.FEATURES:
        assert col in built.columns
    assert np.isnan(built.loc[0, "ventilation_index"])
    assert built.loc[1, "ventilation_index"] == pytest.approx(built.loc[1, "boundary_layer_height"] * 4.0)
    assert built.loc[1, "wind_u"] == pytest.approx(-4.0, abs=1e-6)
    assert built.loc[1, "wind_v"] == pytest.approx(0.0, abs=1e-6)
    assert built.loc[1, "pm_ratio"] == pytest.approx(built.loc[1, "pm2_5"] / (built.loc[1, "pm10"] + 1.0))


def test_leave_one_city_out_spatial_cv_evaluates_all_cities():
    frame = _synthetic_pan_india_frame()
    model, metrics = train_aqi_bias_model._fit_bias_model(frame, run_spatial_cv=True)
    assert model is not None
    spatial = metrics["spatial_cv"]
    assert spatial["n_cities"] == 5
    assert set(spatial["per_city"]) == {"Delhi", "Mumbai", "Bengaluru", "Kolkata", "Jaipur"}
    assert spatial["corrected_mae"] < spatial["raw_mae"]
    assert spatial["mae_reduction_pct"] > 50.0


def test_open_meteo_fetches_blh_pressure_dust_and_aod(monkeypatch):
    seen = {}

    def fake_get(url, *, params, timeout):
        seen[url] = params
        return httpx.Response(200, request=httpx.Request("GET", url), json={
            "timezone": "Asia/Kolkata",
            "current": {"time": "2026-12-22T08:00", "temperature_2m": 18, "uv_index": 2, "weather_code": 0, "pm2_5": 80, "pm10": 140},
            "hourly": {"time": ["2026-12-22T08:00"]},
        })

    monkeypatch.setattr(open_meteo_service.httpx, "get", fake_get)
    open_meteo_service._fetch.cache_clear()
    try:
        open_meteo_service._fetch(open_meteo_service.WEATHER_URL, 28.61, 77.21, 999999)
        open_meteo_service._fetch(open_meteo_service.AIR_URL, 28.61, 77.21, 999999)
    finally:
        open_meteo_service._fetch.cache_clear()

    w_hourly = set(seen[open_meteo_service.WEATHER_URL]["hourly"].split(","))
    w_current = set(seen[open_meteo_service.WEATHER_URL]["current"].split(","))
    a_hourly = set(seen[open_meteo_service.AIR_URL]["hourly"].split(","))
    assert {"boundary_layer_height", "surface_pressure"}.issubset(w_hourly)
    assert "boundary_layer_height" not in w_current
    assert {"dust", "aerosol_optical_depth", "sulphur_dioxide", "carbon_monoxide"}.issubset(a_hourly)


def test_v2_bias_correction_supports_pan_india_and_gates_outside_india(monkeypatch):
    class StubModel:
        def predict(self, rows, num_threads=1):
            assert num_threads == 1
            assert list(rows.columns) == train_aqi_bias_model.FEATURES
            return np.full(len(rows), 20.0)

    bundle = {
        "model": StubModel(),
        "model_version": "aqi-pm25-residual-lightgbm-v2",
        "feature_columns": train_aqi_bias_model.FEATURES,
        "pan_india_eligible": True,
        "stations": {"Delhi": {"latitude": 28.6139, "longitude": 77.2090}},
        "metrics": {
            "mae_reduction_pct": 42.0,
            "pan_india_eligible": True,
            "spatial_cv": {"mae_reduction_pct": 28.5},
        },
    }
    monkeypatch.setattr(open_meteo_service, "load_aqi_bias_model", lambda: bundle)

    ts = "2026-12-22T08:00"
    weather = {
        ts: {
            "temperature_2m": 18.0, "relative_humidity_2m": 70.0,
            "wind_speed_10m": 3.5, "wind_direction_10m": 270.0,
            "boundary_layer_height": 220.0, "surface_pressure": 995.0,
        }
    }
    air = {
        ts: {
            "pm2_5": 60.0, "pm10": 110.0, "nitrogen_dioxide": 25.0, "ozone": 18.0,
            "sulphur_dioxide": 12.0, "carbon_monoxide": 900.0, "dust": 10.0, "aerosol_optical_depth": 0.55,
        }
    }

    # Unseen Indian city (Gwalior): uses pan_india scope and spatial_cv improvement %
    corr_unseen, imp_unseen, scope_unseen, ver_unseen = open_meteo_service._bias_corrections(26.2183, 78.1828, weather, air)
    assert corr_unseen == {ts: 80.0}
    assert imp_unseen == 28.5
    assert scope_unseen == "pan_india"
    assert ver_unseen == "aqi-pm25-residual-lightgbm-v2"

    # Trained metro (Delhi): uses local_station scope and temporal holdout improvement %
    corr_local, imp_local, scope_local, _ = open_meteo_service._bias_corrections(28.6139, 77.2090, weather, air)
    assert corr_local == {ts: 80.0}
    assert imp_local == 42.0
    assert scope_local == "local_station"

    # Outside India (London): withheld
    corr_out, imp_out, scope_out, _ = open_meteo_service._bias_corrections(51.5074, -0.1278, weather, air)
    assert corr_out == {}
    assert imp_out is None
    assert scope_out is None


def test_saved_v2_aqi_bias_bundle_passes_generalization_and_size_gates():
    open_meteo_service.load_aqi_bias_model.cache_clear()
    bundle = open_meteo_service.load_aqi_bias_model()
    assert bundle.get("model_version") == "aqi-pm25-residual-lightgbm-v2"
    assert bundle.get("feature_columns") == train_aqi_bias_model.FEATURES
    assert open_meteo_service.BIAS_MODEL_PATH.stat().st_size < 3_000_000

    metrics = bundle["metrics"]
    assert metrics["corrected_mae"] < metrics["raw_mae"]
    assert isfinite(metrics["mae_reduction_pct"]) and metrics["mae_reduction_pct"] > 5.0
    spatial = metrics["spatial_cv"]
    assert spatial["n_cities"] >= 10
    assert spatial["corrected_mae"] < spatial["raw_mae"]
    assert spatial["mae_reduction_pct"] > 0.0
