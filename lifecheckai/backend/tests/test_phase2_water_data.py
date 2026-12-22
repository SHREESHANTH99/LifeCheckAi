import json
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.services import domestic_water_service, ml_service, water_service

DATA = Path(__file__).resolve().parents[1] / "data"


def test_cgwb_2025_hotspots_parquet_integrity():
    path = DATA / "cgwb_2025_hotspots.parquet"
    assert path.is_file()
    assert path.stat().st_size < 250_000
    df = pd.read_parquet(path)
    assert len(df) >= 3500
    params = set(df["parameter"].astype(str).unique())
    assert {"nitrate", "fluoride", "arsenic_ug_l", "uranium_ug_l", "iron", "ec"}.issubset(params)
    assert df["lat"].between(6, 38).all()
    assert df["lon"].between(68, 98).all()


def test_domestic_impact_surfaces_cgwb_2025_hotspots_and_preserves_untested_honesty():
    domestic_water_service.load_store.cache_clear()
    # Delhi has documented CGWB Pre-Monsoon 2024 Fluoride, Nitrate, Uranium, Lead, and EC hotspots within 25 km
    report = domestic_water_service.get_domestic_impact(28.6139, 77.2090, city="Delhi")
    assert len(report.cgwb_2025_hotspots) >= 3
    hotspot_params = {item.parameter for item in report.cgwb_2025_hotspots}
    assert {"nitrate", "fluoride", "uranium_ug_l", "ec"}.issubset(hotspot_params)
    for item in report.cgwb_2025_hotspots:
        assert item.nearest_distance_km <= 25.0
        assert item.max_value_within_25km >= item.bis_threshold
    # Untested microbial & chemical disclosures remain honest
    assert any("e. coli" in item.lower() for item in report.current_conditions.drinking.untested_critical_params)
    assert any("CGWB Pre-Monsoon 2024 verified exceedances within 25 km" in note for note in report.notes)


def test_borewell_index_uses_official_imd_2025_gridded_rainfall():
    df = pd.read_parquet(DATA / "borewell_latest_index.parquet", columns=["imd_date", "rainfall_departure_pct"])
    assert len(df) == 20127
    assert df["rainfall_departure_pct"].notna().all()
    dates = pd.to_datetime(df["imd_date"])
    assert dates.max() <= pd.Timestamp("2025-12-31")
    assert dates.min() >= pd.Timestamp("2025-01-01")


def test_cpcb_verified_index_repaired_official_years_and_keeps_2021_honest():
    audit = json.loads((DATA / "cpcb_groundwater_verified_v1.audit.json").read_text(encoding="utf-8"))
    df = pd.read_parquet(DATA / "cpcb_groundwater_verified_v1.parquet")
    assert len(df) >= 6500
    for repaired_year in ("2019", "2020", "2022", "2024"):
        assert audit[repaired_year]["suspected_shift_rows"] == {}
    # 2021 remains honestly quarantined until CPCB restores the true 2021 GW PDF
    assert audit["2021"]["parameters"]["ph"]["quarantined"] > 0


def test_retrained_cpcb_classifier_improves_station_disjoint_generalization():
    bundle = ml_service._ensure_model()
    metrics = bundle["metrics"]
    assert metrics["group_cv_roc_auc"] >= 0.86
    assert metrics["temporal_metrics"]["accuracy"] >= 0.79
