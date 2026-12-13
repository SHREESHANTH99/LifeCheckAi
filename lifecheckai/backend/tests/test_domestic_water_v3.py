import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.models.domestic_water import ExceedanceProbability
from lifecheckai.backend.app.services.domestic_water_features import SPATIAL_FIELDS, SpatialHistory, spatial_features
from lifecheckai.backend.app.services.domestic_water_v3 import conformal_bounds
from lifecheckai.backend.scripts import benchmark_domestic_water_v3 as experiment


def test_spatial_features_exclude_self_and_future_even_from_same_aquifer():
    annual = pd.DataFrame({
        "station_id": [1, 2, 3, 4, 5], "year": [2020, 2020, 2020, 2021, 2022],
        "lat": [23.0] * 5, "lon": [78.0, 78.01, 78.02, 78.001, 78.002],
        "aquifer_pas_code": ["A", "B", "A", "A", "A"], "hardness": [980, 42, 60, 999, 1000],
    })
    for name in SPATIAL_FIELDS:
        annual[name] = 1.0
    rows = annual.iloc[[0]].assign(year=2021)
    features = spatial_features(rows, annual, "hardness").iloc[0]
    assert features["nn1_val"] == 42
    assert features["nn2_val"] == 60
    assert features["nn1_dist_km"] > 0
    assert features["same_aquifer_idw5"] == 60
    assert features["neighbor_iqr"] == pytest.approx(9)


def test_all_district_reference_pools_exclude_the_test_district_and_future():
    panel = pd.DataFrame([
        {"station_id": district, "year": year, "district_group": str(district),
         "lat": 23.0, "lon": 78 + district / 10, "hardness": district + 1000 * (year == 2022),
         "aquifer_pas_code": "A"}
        for district in range(5) for year in (2020, 2021, 2022)
    ])
    for training, holdout, reference in experiment.district_folds(panel, panel):
        assert holdout.year.eq(2022).all()
        assert reference.year.le(2021).all()
        assert set(holdout.district_group).isdisjoint(reference.district_group)
        assert set(training.district_group).isdisjoint(holdout.district_group)
        reference = reference.sort_values("year")
        spatial = SpatialHistory(reference, "hardness", covariates={}).features(holdout).iloc[0]
        assert spatial["nn1_val"] in set(reference.hardness)
        assert spatial["nn1_val"] != holdout.station_id.iloc[0]


@pytest.mark.parametrize(("target", "point"), [("hardness", 600.0), ("ph", 7.0)])
def test_cqr_finite_sample_rank_and_point_inclusion(target, point):
    lower = np.zeros(5)
    upper = np.ones(5)
    observed = np.array([0.5, 0.25, 1, 2, 3])
    assert experiment.conformal_adjustment(lower, upper, observed) == 2
    low, high = conformal_bounds(1.0, -0.1, 0.4, point, target)
    assert 0 <= low <= point <= high


def test_monotonic_exceedance_input_and_response_probabilities():
    observed = np.linspace(0, 400, 200)
    x = pd.DataFrame({"nn1_val": observed, **{name: "A" for name in experiment.v2.CATEGORIES}})
    fitted = experiment.fit(x, observed > 200, objective="binary", n_estimators=30,
                            min_child_samples=5, monotone_constraints=[1, 0, 0, 0])
    raw = experiment.probability(fitted, x)
    calibration = experiment.calibrator("sigmoid", raw, observed > 200)
    p = experiment.calibrated("sigmoid", calibration, raw)
    assert np.all((0 <= p) & (p <= 1))
    assert np.all(np.diff(p) >= -1e-12)
    assert p[0] < p[-1]
    with pytest.raises(ValueError):
        ExceedanceProbability(probability=1.2, threshold_mg_l=200, label="Hardness", evidence_mode="local_station")
