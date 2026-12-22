from pathlib import Path
from math import isfinite
import sys

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.services import ml_service, water_service
from lifecheckai.backend.scripts import train_aqi_bias_model


def _station_records() -> pd.DataFrame:
    rows = []
    for station in range(20):
        breach = station % 2
        for year in (2019, 2020, 2021, 2022, 2024):
            rows.append({
                "Year": year, "State": "Delhi", "station_key": str(station),
                "pH_Mean": 7.1, "TDS_Mean": 150 + breach * 2200, "Conductivity_Mean": 100 + breach * 500,
                "Nitrate_as_NO3_Mean": 4, "Arsenic_Mean": 0.003, "Fluoride_Mean": 0.6,
                "Fecal_Coliform_Mean": breach, "Total_Coliform_Mean": breach,
            })
    return pd.DataFrame(rows)


@pytest.fixture
def labeled_panel():
    return ml_service.build_station_panel(_station_records()).dropna(subset=[ml_service.TARGET]).reset_index(drop=True)


def test_temporal_holdout_separates_features_and_label_years(labeled_panel):
    train, test = ml_service.temporal_split(labeled_panel)
    assert train["year"].max() < test["year"].min()
    assert train["target_year"].max() < test["target_year"].min()
    assert ((train["year"] == 2021) & (train["target_year"] == 2022)).any()
    assert test["target_year"].eq(2024).all()
    assert test["year"].eq(2022).all()


def test_group_folds_exclude_held_out_stations_from_history(labeled_panel):
    folds = list(ml_service.station_group_folds(labeled_panel))
    assert len(folds) == 5
    for train_ids, validation_ids in folds:
        train, validation = labeled_panel.iloc[train_ids], labeled_panel.iloc[validation_ids]
        assert set(train["station_code"]).isdisjoint(validation["station_code"])
        histories = ml_service._fit_breach_history(train)
        features = ml_service._features(validation, histories)
        assert features["station_breach_rate"].isna().all()
        first_year = validation["year"].eq(labeled_panel["year"].min())
        assert features.loc[first_year, "state_breach_rate"].isna().all()
        assert features.loc[~first_year, "state_breach_rate"].notna().all()


def test_panel_pairs_next_observed_year_and_excludes_unmeasured_targets():
    records = _station_records()
    records = records[records["station_key"].eq("0") & records["Year"].isin([2019, 2022, 2024])].copy()
    columns = ["pH_Mean", "TDS_Mean", "Conductivity_Mean", "Nitrate_as_NO3_Mean", "Arsenic_Mean", "Fluoride_Mean"]
    records.loc[records["Year"].eq(2024), columns] = None
    panel = ml_service.build_station_panel(records).set_index("year")
    assert panel.loc[2019, "target_year"] == 2022
    assert panel.loc[2019, ml_service.TARGET] == 0
    assert panel.loc[2022, "target_year"] == 2024
    assert panel.loc[2022, "tds_lag1"] == 150
    assert pd.isna(panel.loc[2022, ml_service.TARGET])
    assert pd.isna(panel.loc[2024, "arsenic"])


def test_stage_b_ignores_legacy_flags_without_imputing_missing_readings():
    records = _station_records().query("station_key == '0'").copy()
    records["TDS_Exceeds_BIS"] = "TRUE"
    records["Fluoride_Exceeds_BIS"] = 1
    records["Arsenic_Exceeds_BIS"] = True
    records.loc[records["Year"].eq(2020), ["TDS_Mean", "Arsenic_Mean", "Fluoride_Mean"]] = None
    records.loc[records["Year"].eq(2022), ["TDS_Mean", "TDS_Exceeds_BIS"]] = [2200, "FALSE"]
    panel = ml_service.build_station_panel(records).set_index("year", drop=False).rename_axis("sample_year")
    assert panel.loc[2019, ml_service.TARGET] == 0
    assert panel.loc[2021, ml_service.TARGET] == 1
    features = ml_service._features(panel, ml_service._fit_breach_history(panel))
    assert features.loc[2020, ["tds", "arsenic", "fluoride"]].isna().all()
    assert not any(name in {"year", "target_year"} or name.endswith("_is_missing") for name in features)


def test_saved_model_has_two_class_groundwater_holdout_and_real_shap():
    bundle = ml_service._ensure_model()
    metrics = bundle["metrics"]
    temporal = metrics["temporal_metrics"]
    assert max(temporal["train_target_years"]) == 2022
    assert temporal["test_target_years"] == [2024]
    for split in ("train", "test"):
        assert all(temporal[f"{split}_class_counts"][label] > 0 for label in ("0", "1"))
        assert set(temporal[f"{split}_source_counts"]) == {"groundwater"}
    assert isfinite(temporal["roc_auc"]) and temporal["roc_auc"] > 0.5
    assert isfinite(temporal["pr_auc"])
    assert isfinite(metrics["group_cv_roc_auc"]) and metrics["group_cv_roc_auc"] > 0.5
    records = water_service.get_water_dataframe()
    first = records.loc[records["Year"].idxmax()]
    station = records[records["State"].eq(first["State"]) & records["station_key"].eq(first["station_key"])]
    result = ml_service._build_prediction({"state": first["State"], "scope": "station", "frame": station})
    assert result["shap_drivers"]


def _predict_station(frame: pd.DataFrame, monkeypatch, bundle: dict) -> dict:
    monkeypatch.setattr(ml_service, "_ensure_model", lambda: bundle)
    return ml_service._build_prediction({"state": "Delhi", "scope": "station", "frame": frame})


def test_fecal_coliform_violation_overrides_low_forecast_risk(monkeypatch):
    records = _station_records().query("station_key == '0'").copy()
    records.loc[records["Year"].eq(2024), "Fecal_Coliform_Mean"] = 1
    monkeypatch.setattr(ml_service, "_deterioration_forecast", lambda *_: (0.01, [], "0"))
    result = _predict_station(records, monkeypatch, {})
    assert result["deterioration_risk_prob"] == 0.01
    assert result["drinkable"] is False
    assert result["bis_status"] == "not_drinkable"
    assert "fecal_coliform" in result["bis_violations"]
    assert result["violations"][0]["status"] == "critical"


def test_missing_arsenic_and_fluoride_remain_unverified(monkeypatch):
    records = _station_records().query("station_key == '0'").drop(columns=["Arsenic_Mean", "Fluoride_Mean"])
    result = _predict_station(records, monkeypatch, {})
    assert result["drinkable"] is False
    assert result["bis_status"] == "unverified"
    assert result["untested_critical_params"] == ["arsenic", "fluoride"]


def test_model_failure_keeps_confirmed_bis_violation(monkeypatch):
    def fail(*_):
        raise ValueError("Invalid model bundle")

    records = _station_records().query("station_key == '1'")
    monkeypatch.setattr(ml_service, "_deterioration_forecast", fail)
    result = _predict_station(records, monkeypatch, {})
    assert result["drinkable"] is False
    assert result["bis_status"] == "not_drinkable"
    assert result["deterioration_model_status"] == "unavailable"


def test_combined_nitrogen_does_not_verify_nitrate(monkeypatch):
    records = _station_records().query("station_key == '0'").rename(
        columns={"Nitrate_as_NO3_Mean": "NitrateN_NitriteN_Mean"}
    )
    result = _predict_station(records, monkeypatch, {})
    assert result["untested_critical_params"] == ["nitrate"]
    assert result["reported_nitrate_nitrite_as_n"] == 4
    assert result["parameters"]["nitrate"] is None


def test_predict_returns_shap_drivers_from_a_real_lightgbm_model(monkeypatch, labeled_panel):
    model, histories = ml_service._fit_classifier(labeled_panel)
    records = _station_records().query("station_key == '1'")
    result = _predict_station(records, monkeypatch, {"model": model, "histories": histories})
    assert 0 <= result["deterioration_risk_prob"] <= 1
    assert 1 <= len(result["shap_drivers"]) <= 3
    for driver in result["shap_drivers"]:
        assert set(driver) == {"feature", "impact", "direction"}
        assert driver["feature"] in ml_service.FEATURE_COLUMNS
        assert isinstance(driver["impact"], float)
        assert driver["direction"] == ("increases_risk" if driver["impact"] > 0 else "decreases_risk")


def test_aqi_bias_model_keeps_same_hour_across_cities_in_one_split():
    hours = pd.date_range("2026-10-01", periods=50, freq="h", tz="UTC")
    frame = pd.DataFrame([
        {
            "time": hour, "city": city, "actual_pm25": 40.0, "pm2_5": 30.0, "pm10": 55.0,
            "nitrogen_dioxide": 2.0, "ozone": 15.0, "temperature_2m": 22.0, "relative_humidity_2m": 55.0,
            "wind_speed_10m": 5.0, "wind_direction_10m": 90.0,
        }
        for hour in reversed(hours)
        for city in train_aqi_bias_model.CITIES
    ])
    train, test = train_aqi_bias_model.chronological_split(frame)
    assert train["time"].max() < test["time"].min()
    assert len(train) == 160 and len(test) == 40
    _, metrics = train_aqi_bias_model._fit_bias_model(frame)
    assert metrics["raw_mae"] == 10.0
    assert metrics["corrected_mae"] == pytest.approx(0)


def test_nearby_ranks_cached_parquet_coordinates(monkeypatch):
    from types import SimpleNamespace

    coordinates = pd.DataFrame([
        {"state": "Delhi", "station_id": "2", "latitude": 28.7, "longitude": 77.2, "coordinate_source": "city_centroid", "city": "Delhi"},
        {"state": "Delhi", "station_id": "1", "latitude": 28.6, "longitude": 77.2, "coordinate_source": "cpcb_station", "city": float("nan")},
    ])
    stations = [
        {"id": code, "name": f"Station {code}", "sample_count": 1, "years": [2024]}
        for code in ["1", "2"]
    ]
    monkeypatch.setattr(water_service, "STATIONS_PATH", SimpleNamespace(stat=lambda: SimpleNamespace(st_mtime_ns=1)))
    monkeypatch.setattr(water_service, "_load_station_coordinates", lambda _: coordinates)
    monkeypatch.setattr(water_service, "_station_catalog_by_state", lambda: {"Delhi": stations})
    monkeypatch.setattr(water_service, "get_water_dataframe", _station_records)
    selected = water_service.select_records_by_coordinates(28.6, 77.2)
    assert selected["matched_station"]["id"] == "1"
    assert selected["distance_km"] == 0
    assert selected["resolved_place"]["city"] is None
    assert selected["frame"]["station_key"].unique().tolist() == ["1"]
    assert selected["nearby_stations"][1].get("distance_km") is None
    centroid_only = coordinates.loc[coordinates["station_id"].eq("2")]
    monkeypatch.setattr(water_service, "_load_station_coordinates", lambda _: centroid_only)
    centroid = water_service.select_records_by_coordinates(28.7, 77.2)
    assert centroid["matched_station"]["coordinate_source"] == "city_centroid"
    assert centroid["distance_km"] is None


def test_impossible_ph_is_quarantined_before_station_aggregation():
    records = _station_records().copy()
    records.loc[:, "pH_Mean"] = 2150.02
    records.loc[:, "pH_Min"] = -1
    records.loc[:, "pH_Max"] = 2870
    from lifecheckai.backend.app.services.ml_service import _station_readings

    readings = _station_readings(records)
    assert not readings.empty
    assert readings[["ph", "ph_min", "ph_max"]].isna().all().all()


def test_shift_signatures_quarantine_ranges_without_reassigning_values():
    frame = pd.DataFrame([
        [2019, 22, 4.5, 7.5, 5010, 2, 2, None],
        [2020, 28, 7.7, 772, None, 2, 2, 430],
        [2021, 7.2, None, None, 1.37, 500, 0.2, None],
        [2024, 25, 7.2, 12, 1, 1, 7.5, 0.1],
    ], columns=["Year", "Temp_Mean", "pH_Mean", "Conductivity_Mean", "BOD_Mean",
                "Total_Coliform_Mean", "TDS_Mean", "Fluoride_Mean"])
    frame = frame.reindex(columns=water_service.RECORD_COLUMNS)
    frame["TDS_Min"] = frame["TDS_Mean"]
    water_service.quarantine_shifted_columns(frame)
    assert frame.loc[:2, ["TDS_Mean", "TDS_Min"]].isna().all().all()
    assert pd.isna(frame.loc[0, "BOD_Mean"])
    assert frame.loc[1, "pH_Mean"] == 7.7
    assert pd.isna(frame.loc[2, "pH_Mean"])
    assert frame.loc[3, "TDS_Mean"] == 7.5
