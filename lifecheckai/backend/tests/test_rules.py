import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.routes import safety
from lifecheckai.backend.app.utils.rules import (
    air_safety,
    aqi_safety_score,
    evaluate_bis_is10500,
    overall_safety,
    pollen_safety,
    weather_safety,
)


@pytest.mark.parametrize(
    ("lower", "upper", "category"),
    [
        (0, 50, "Good"),
        (51, 100, "Satisfactory"),
        (101, 200, "Moderately Polluted"),
        (201, 300, "Poor"),
        (301, 400, "Very Poor"),
        (401, 550, "Severe"),
    ],
)
def test_cpcb_categories(lower, upper, category):
    assert air_safety(lower)["level"] == category
    assert air_safety(upper)["level"] == category


def test_aqi_score_separation():
    assert 25 <= aqi_safety_score(260) <= 35
    assert 2 <= aqi_safety_score(480) <= 8
    assert aqi_safety_score(260) > aqi_safety_score(480) > 0


@pytest.mark.parametrize("level", [4, 5])
def test_high_pollen_forces_caution(level):
    pollen = pollen_safety({"grass": {"level": level}})
    assert overall_safety(air_safety(25), weather_safety(25), pollen)["verdict"] == "CAUTION"


def test_outdoor_score_is_independent_of_groundwater(monkeypatch):
    monkeypatch.setattr(safety, "get_state_data", lambda *_: None)
    monkeypatch.setattr(safety, "record_aqi", lambda *_: [])
    monkeypatch.setattr(safety, "record_alerts", lambda *_: None)
    monkeypatch.setattr(safety, "record_snapshot", lambda *_: None)
    snapshot_inputs = {
        "city": "Delhi",
        "coords": {"lat": 28.6, "lon": 77.2},
        "air_data": {"aqi": 25},
        "weather_data": {"temp": 25, "condition": "Clear", "uv_index": 2},
        "pollen_data": {"grass": {"level": 1}},
    }
    monkeypatch.setattr(safety, "analyze_trend", lambda _: {"latest_tds": 400})
    good_water = safety._build_snapshot(**snapshot_inputs)
    monkeypatch.setattr(safety, "analyze_trend", lambda _: {"latest_tds": 3500})
    poor_water = safety._build_snapshot(**snapshot_inputs)

    assert good_water["water_baseline_score"] > poor_water["water_baseline_score"]
    assert good_water["outdoor_score"] == poor_water["outdoor_score"] == poor_water["composite_score"]
    legacy = {**poor_water, "composite_score": 20}
    del legacy["outdoor_score"]
    assert safety._normalize_snapshot_payload(legacy) == poor_water


@pytest.mark.parametrize(
    ("signal", "risky_reading"),
    [
        ("air", {"aqi": 260}),
        ("weather", {"temp": 42, "condition": "Clear", "uv_index": 2}),
        ("weather", {"temp": 25, "condition": "Thunderstorm", "uv_index": 2}),
        ("weather", {"temp": 25, "condition": "Clear", "uv_index": 9}),
        ("pollen", {"level": "High"}),
    ],
)
def test_outdoor_score_responds_to_live_risk(signal, risky_reading):
    snapshot = {
        "air": {"aqi": 25},
        "weather": {"temp": 25, "condition": "Clear", "uv_index": 2},
        "pollen": {"level": "Low"},
    }
    safe_score = safety._snapshot_scores(snapshot)["outdoor_score"]
    risky_score = safety._snapshot_scores({**snapshot, signal: risky_reading})["outdoor_score"]
    assert risky_score < safe_score


@pytest.fixture
def passing_water():
    return {
        "fecal_coliform": 0,
        "total_coliform": 0,
        "arsenic": 0.01,
        "fluoride": 1.5,
        "nitrate": 45,
        "ph": 6.5,
        "tds": 2000,
        "bod": 5,
        "conductivity": 3000,
    }


@pytest.mark.parametrize(
    ("parameter", "value"),
    [
        ("fecal_coliform", 1),
        ("total_coliform", 1),
        ("arsenic", 0.011),
        ("fluoride", 1.6),
        ("nitrate", 46),
        ("ph", 6.4),
        ("ph", 8.6),
        ("tds", 2001),
        ("bod", 6),
        ("conductivity", 3001),
    ],
)
def test_bis_rejects_limit_violations(passing_water, parameter, value):
    result = evaluate_bis_is10500({**passing_water, parameter: value})
    assert result["drinkable"] is False
    assert result["status"] == "not_drinkable"
    assert result["violations"] == [parameter]


def test_bis_flags_untested_critical_parameters(passing_water):
    del passing_water["arsenic"]
    del passing_water["fluoride"]
    passing_water["tds"] = float("nan")
    passing_water["nitrate"] = None
    assert evaluate_bis_is10500(passing_water) == {
        "drinkable": False,
        "status": "unverified",
        "violations": [],
        "untested_critical_params": ["arsenic", "fluoride", "nitrate", "tds"],
        "standard": "BIS IS 10500:2012",
    }


def test_bis_accepts_values_at_limits(passing_water):
    result = evaluate_bis_is10500(passing_water)
    assert result["status"] == "drinkable"
    assert result["drinkable"] is True
