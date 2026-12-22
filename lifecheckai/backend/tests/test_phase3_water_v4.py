import json
from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.services import domestic_water_service

DATA = Path(__file__).resolve().parents[1] / "data"
MODELS = Path(__file__).resolve().parents[1] / "models"


def test_phase3_artifacts_exist_and_stay_compact():
    assert (DATA / "ingres_district_extraction.parquet").stat().st_size < 200_000
    assert (DATA / "jjm_rural_supply_context.parquet").stat().st_size < 100_000
    assert (MODELS / "domestic_water_v4_suite.joblib").stat().st_size < 4_000_000
    metrics = json.loads((MODELS / "domestic_water_v4_metrics.json").read_text(encoding="utf-8"))
    for target in ("hardness", "tds", "chloride", "sulphate"):
        assert metrics["point_models"][target]["temporal_delta_pct"] < 0
        assert metrics["point_models"][target]["spatial_delta_pct"] < 0
    for key in ("tds_gt_500", "chloride_gt_250"):
        assert metrics["bis_classifiers"][key]["promoted"] is True
        assert metrics["bis_classifiers"][key]["temporal"]["ece"] < 0.10
        assert metrics["bis_classifiers"][key]["spatial"]["ece"] < 0.10
    for key in ("nitrate_gt_45", "fluoride_gt_1_5", "uranium_gt_30", "arsenic_gt_10"):
        assert metrics["regional_screening"][key]["district_cv_roc_auc"] >= 0.75


def test_domestic_impact_serves_v4_geophysical_forecasts_mondrian_and_contexts():
    domestic_water_service.load_store.cache_clear()
    report = domestic_water_service.get_domestic_impact(28.6139, 77.2090, city="Delhi")

    # Promoted v4 geophysical point forecasts + Mondrian conformal on chloride
    for target in ("hardness", "tds", "chloride", "sulphate"):
        assert report.forecasts[target].forecast_regime == "geophysical_v4"
    assert report.forecasts["chloride"].uncertainty_method == "mondrian_conformal"
    assert report.forecasts["hardness"].shap_drivers
    assert report.forecasts["tds"].shap_drivers

    # Promoted v4 calibrated BIS exceedance classifiers
    assert {"tds_gt_500", "chloride_gt_250"}.issubset(report.exceedance_probabilities)
    for item in report.exceedance_probabilities.values():
        assert 0.0 <= item.probability <= 1.0

    # Podgorski regional screening risks for Nitrate, Fluoride, Uranium, Arsenic
    assert {"nitrate_gt_45", "fluoride_gt_1_5", "uranium_gt_30", "arsenic_gt_10"} == set(report.regional_screening_risks)
    for risk in report.regional_screening_risks.values():
        assert 0.0 <= risk.screening_probability <= 1.0
        assert risk.district_cv_roc_auc >= 0.75

    # Official IN-GRES 2025 extraction context
    assert report.ingres_extraction_context is not None
    assert report.ingres_extraction_context.assessment_year == 2025
    assert report.ingres_extraction_context.stage_of_extraction_pct is not None


def test_jjm_rural_supply_context_includes_up_microbial_rates():
    domestic_water_service.load_store.cache_clear()
    # Lucknow (Uttar Pradesh)
    report = domestic_water_service.get_domestic_impact(26.8467, 80.9462, city="Lucknow")
    assert report.jjm_rural_supply_context is not None
    assert report.jjm_rural_supply_context.lab_samples_tested > 0
    assert report.jjm_rural_supply_context.up_ecoli_contamination_rate_pct is not None
    assert report.jjm_rural_supply_context.up_total_coliform_contamination_rate_pct is not None
    assert report.mineral_history is not None
    assert len(report.mineral_history.points) >= 5
    assert report.mineral_history.years == sorted(report.mineral_history.years)
