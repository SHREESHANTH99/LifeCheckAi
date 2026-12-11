from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
import logging
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import (
    accuracy_score,
    average_precision_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import GroupKFold

from lifecheckai.backend.app.services.water_service import (
    DATA_PATH,
    PARAMETER_COLUMN_MAP,
    PARAMETER_RANGE_COLUMN_MAP,
    PARAM_NAMES,
    _format_station_code,
    _normalize_text,
    get_water_dataframe,
    select_records,
    select_records_by_coordinates,
)
from lifecheckai.backend.app.utils.rules import evaluate_bis_is10500

logger = logging.getLogger(__name__)

MODEL_VERSION = "water-bis-lightgbm-v1"
MODEL_DIR = Path(__file__).resolve().parents[2] / "models"
MODEL_PATH = MODEL_DIR / "water_quality_model.joblib"
TARGET = "will_breach_bis_next_year"
TRAIN_THROUGH_YEAR = 2021
STATION_KEYS = ["water_source", "state", "station_code"]
READINGS = [*PARAM_NAMES, "nitrate_nitrite_as_n", "river_reported_nitrate", "dissolved_oxygen"]
READING_COLUMNS = {
    **{parameter: (column, *PARAMETER_RANGE_COLUMN_MAP[parameter]) for parameter, column in PARAMETER_COLUMN_MAP.items()},
    "nitrate": ("Nitrate_as_NO3_Mean", "Nitrate_as_NO3_Min", "Nitrate_as_NO3_Max"),
    "nitrate_nitrite_as_n": (PARAMETER_COLUMN_MAP["nitrate"], *PARAMETER_RANGE_COLUMN_MAP["nitrate"]),
}
RIVER_PARAMETERS = {
    "temperature": "Temperature", "ph": "pH", "conductivity": "Conductivity",
    "bod": "BOD", "river_reported_nitrate": "Nitrate", "fecal_coliform": "Faecal_Coliform",
    "total_coliform": "Total_Coliform", "dissolved_oxygen": "DO",
}
HISTORY_KEYS = {
    "station_breach_rate": STATION_KEYS,
    "state_breach_rate": ["water_source", "state"],
}
FEATURE_COLUMNS = [
    "year", "is_river",
    *(feature for param in READINGS for feature in (param, f"{param}_lag1", f"{param}_yoy_delta", f"{param}_is_missing")),
    *HISTORY_KEYS,
]
LABEL_DEFINITION = "BIS breach at the same station in the next calendar year. Unverified outcomes are excluded."

PARAMETER_GUIDELINES: dict[str, dict[str, Any]] = {
    "temperature": {
        "label": "Temperature",
        "unit": "C",
        "ideal_max": 30.0,
        "critical_max": 35.0,
    },
    "ph": {
        "label": "pH",
        "unit": "",
        "ideal_min": 6.5,
        "ideal_max": 8.5,
        "critical_min": 6.5,
        "critical_max": 8.5,
    },
    "conductivity": {
        "label": "Conductivity",
        "unit": "uS/cm",
        "ideal_max": 1500.0,
        "critical_max": 3000.0,
    },
    "bod": {
        "label": "BOD",
        "unit": "mg/L",
        "ideal_max": 3.0,
        "critical_max": 5.0,
    },
    "nitrate": {
        "label": "Nitrate",
        "unit": "mg/L",
        "ideal_max": 45.0,
        "critical_max": 45.0,
    },
    "fecal_coliform": {
        "label": "Fecal Coliform",
        "unit": "MPN/100mL",
        "ideal_max": 0.0,
        "critical_max": 0.0,
    },
    "total_coliform": {
        "label": "Total Coliform",
        "unit": "MPN/100mL",
        "ideal_max": 0.0,
        "critical_max": 0.0,
    },
    "tds": {
        "label": "TDS",
        "unit": "mg/L",
        "ideal_max": 500.0,
        "critical_max": 2000.0,
    },
    "fluoride": {
        "label": "Fluoride",
        "unit": "mg/L",
        "ideal_max": 1.0,
        "critical_max": 1.5,
    },
    "arsenic": {
        "label": "Arsenic",
        "unit": "mg/L",
        "ideal_max": 0.01,
        "critical_max": 0.01,
    },
}

def _safe_float(value: Any) -> float | None:
    if value is None or pd.isna(value) or not np.isfinite(value):
        return None
    return float(value)


def _river_records() -> pd.DataFrame:
    frames = []
    for path in sorted(DATA_PATH.glob("raw/cpcb_river/gee_stations_*.csv")):
        year = path.stem.rsplit("_", 1)[-1]
        if not year.isdigit() or int(year) < 2023:
            continue

        columns = {"Station_Code", "State", "Location"}
        columns.update(f"{name}_{bound}" for name in RIVER_PARAMETERS.values() for bound in ("Min", "Max"))
        data = pd.read_csv(path, usecols=lambda name: name in columns, dtype={"Station_Code": "string"})
        if not {"Station_Code", "State"} <= set(data):
            continue

        data["Year"] = int(year)
        data["water_source"] = "river"
        data["station_key"] = data["Station_Code"].map(_format_station_code)
        if "Location" in data:
            data["station_key"] = data["station_key"].where(data["station_key"].ne(""), data["Location"].map(_normalize_text))
        for parameter, name in RIVER_PARAMETERS.items():
            lower = pd.to_numeric(data.get(f"{name}_Min", pd.Series(np.nan, index=data.index)), errors="coerce")
            upper = pd.to_numeric(data.get(f"{name}_Max", pd.Series(np.nan, index=data.index)), errors="coerce")
            if parameter in PARAMETER_COLUMN_MAP:
                min_column, max_column = PARAMETER_RANGE_COLUMN_MAP[parameter]
                data[min_column], data[max_column] = lower, upper
            data[PARAMETER_COLUMN_MAP.get(parameter, parameter)] = pd.concat([lower, upper], axis=1).mean(axis=1)
        frames.append(data)
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()


def _station_readings(records: pd.DataFrame) -> pd.DataFrame:
    if records.empty:
        return pd.DataFrame()

    identity = pd.DataFrame({
        "year": pd.to_numeric(records["Year"], errors="coerce"),
        "state": records["State"].fillna("").map(_normalize_text),
        "station_code": records["station_key"].fillna("").astype(str),
        "water_source": records.get("water_source", pd.Series("groundwater", index=records.index)).fillna("groundwater"),
    })
    values = {}
    for parameter in READINGS:
        columns = READING_COLUMNS.get(parameter, (parameter,))
        observations = records.reindex(columns=columns).apply(pd.to_numeric, errors="coerce")
        observations = observations.replace([np.inf, -np.inf], np.nan)
        values[parameter] = observations.iloc[:, 0]
        values[f"{parameter}_min"] = observations.min(axis=1)
        values[f"{parameter}_max"] = observations.max(axis=1)

    working = pd.concat([identity, pd.DataFrame(values, index=records.index)], axis=1).dropna(subset=["year"])
    working = working[working["station_code"].ne("") & working["state"].ne("")]
    working["year"] = working["year"].astype(int)
    aggregations = {
        column: "min" if column.endswith("_min") else "max" if column.endswith("_max") else "mean"
        for column in values
    }
    return working.groupby([*STATION_KEYS, "year"], as_index=False).agg(aggregations)


def _bis_assessment(readings: dict) -> tuple[dict, dict]:
    upper = {name: readings.get(f"{name}_max", readings.get(name)) for name in PARAM_NAMES}
    lower_ph = readings.get("ph_min", upper["ph"])
    result = evaluate_bis_is10500(upper)
    if lower_ph != upper["ph"]:
        lower_result = evaluate_bis_is10500({**upper, "ph": lower_ph})
        if "ph" in lower_result["violations"]:
            upper["ph"] = lower_ph
            result = lower_result
    return result, upper


def build_station_panel(records: pd.DataFrame) -> pd.DataFrame:
    panel = _station_readings(records)
    if panel.empty:
        return panel

    statuses = [_bis_assessment(row)[0]["status"] for row in panel.to_dict("records")]
    panel["bis_breach"] = pd.Series(statuses, index=panel.index).map({"drinkable": 0.0, "not_drinkable": 1.0})
    panel = panel.sort_values([*STATION_KEYS, "year"]).reset_index(drop=True)
    stations = panel.groupby(STATION_KEYS, sort=False)
    previous_year = stations["year"].shift()
    lagged = stations[READINGS].shift().where(panel["year"].eq(previous_year + 1), axis=0)
    following_year = stations["year"].shift(-1)
    features = {
        "is_river": panel["water_source"].eq("river").astype(int),
        "target_year": following_year.where(following_year.eq(panel["year"] + 1)),
        TARGET: stations["bis_breach"].shift(-1).where(following_year.eq(panel["year"] + 1)),
    }
    for parameter in READINGS:
        features[f"{parameter}_lag1"] = lagged[parameter]
        features[f"{parameter}_yoy_delta"] = panel[parameter] - lagged[parameter]
        features[f"{parameter}_is_missing"] = panel[parameter].isna().astype(int)
    return pd.concat([panel, pd.DataFrame(features, index=panel.index)], axis=1)


def temporal_split(labeled: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    train = labeled[labeled["target_year"].le(TRAIN_THROUGH_YEAR)]
    test = labeled[labeled["year"].gt(TRAIN_THROUGH_YEAR)]
    return train, test


def station_group_folds(labeled: pd.DataFrame):
    return GroupKFold(n_splits=5).split(labeled, groups=labeled["station_code"])


def _fit_breach_history(training: pd.DataFrame) -> dict[str, pd.DataFrame]:
    observed = training.dropna(subset=["bis_breach"]).sort_values("year")
    histories = {}
    for feature, keys in HISTORY_KEYS.items():
        yearly = observed.groupby([*keys, "year"], as_index=False)["bis_breach"].agg(
            breaches="sum", observations="count",
        ).sort_values("year")
        running = yearly.groupby(keys, sort=False)[["breaches", "observations"]].cumsum()
        yearly[feature] = running["breaches"] / running["observations"]
        histories[feature] = yearly[[*keys, "year", feature]]
    return histories


def _features(rows: pd.DataFrame, histories: dict[str, pd.DataFrame]) -> pd.DataFrame:
    x = rows.reindex(columns=FEATURE_COLUMNS).copy()
    for feature, keys in HISTORY_KEYS.items():
        history = histories[feature]
        if history.empty:
            continue
        ordered = rows[[*keys, "year"]].assign(row_order=np.arange(len(rows))).sort_values("year")
        merged = pd.merge_asof(ordered, history, on="year", by=keys, allow_exact_matches=False)
        x[feature] = merged.sort_values("row_order")[feature].to_numpy()
    return x


def _fit_classifier(training: pd.DataFrame) -> tuple[LGBMClassifier, dict[str, pd.DataFrame]]:
    histories = _fit_breach_history(training)
    model = LGBMClassifier(
        objective="binary", n_estimators=100, learning_rate=0.05, num_leaves=15,
        min_child_samples=8, reg_lambda=1.0, random_state=42, n_jobs=2, verbosity=-1,
    )
    model.fit(_features(training, histories), training[TARGET].astype(int))
    return model, histories


def _probabilities(model: LGBMClassifier, features: pd.DataFrame) -> np.ndarray:
    if len(model.classes_) == 1:
        return np.full(len(features), float(model.classes_[0]))
    return model.predict_proba(features)[:, list(model.classes_).index(1)]


def _roc_auc(labels: pd.Series, probabilities: np.ndarray) -> float | None:
    return round(float(roc_auc_score(labels, probabilities)), 4) if labels.nunique() == 2 else None


def _classification_metrics(labels: pd.Series, probabilities: np.ndarray) -> dict:
    predicted = probabilities >= 0.5
    return {
        "accuracy": round(accuracy_score(labels, predicted), 4),
        "roc_auc": _roc_auc(labels, probabilities),
        "pr_auc": round(average_precision_score(labels, probabilities), 4) if labels.nunique() == 2 else None,
        "f1_score": round(f1_score(labels, predicted, zero_division=0), 4),
        "precision": round(precision_score(labels, predicted, zero_division=0), 4),
        "recall": round(recall_score(labels, predicted, zero_division=0), 4),
        "confusion_matrix": confusion_matrix(labels, predicted, labels=[0, 1]).tolist(),
    }


def train_model(force: bool = False) -> dict:
    if not force:
        bundle = _ensure_model()
        if bundle:
            return dict(bundle["metrics"])

    records = pd.concat([get_water_dataframe(), _river_records()], ignore_index=True)
    panel = build_station_panel(records)
    if panel.empty:
        return {"error": "No station-year water quality data found."}

    labeled = panel.dropna(subset=[TARGET]).reset_index(drop=True)
    train, test = temporal_split(labeled)
    if train.empty or test.empty or labeled["station_code"].nunique() < 5:
        return {
            "error": "Insufficient observed BIS outcomes for a temporal holdout and five station folds.",
            "train_samples": len(train), "test_samples": len(test),
            "train_breaches": int(train[TARGET].sum()), "labeled_stations": int(labeled["station_code"].nunique()),
        }

    model, histories = _fit_classifier(train)
    temporal = {
        **_classification_metrics(test[TARGET], _probabilities(model, _features(test, histories))),
        "train_samples": len(train), "test_samples": len(test),
        "train_years": sorted(train["year"].unique().tolist()),
        "test_years": sorted(test["year"].unique().tolist()),
        "train_breaches": int(train[TARGET].sum()),
        "test_breaches": int(test[TARGET].sum()),
        "train_source_counts": train["water_source"].value_counts().to_dict(),
        "test_source_counts": test["water_source"].value_counts().to_dict(),
        "training_mode": "classifier" if train[TARGET].nunique() == 2 else "single_class_baseline",
    }

    group_auc = []
    for fit_indices, validation_indices in station_group_folds(labeled):
        fit, validation = labeled.iloc[fit_indices], labeled.iloc[validation_indices]
        fold_model, fold_histories = _fit_classifier(fit)
        group_auc.append(_roc_auc(validation[TARGET], _probabilities(fold_model, _features(validation, fold_histories))))

    model, histories = _fit_classifier(labeled)
    valid_auc = [score for score in group_auc if score is not None]
    trained_at = datetime.now(timezone.utc).isoformat()
    metrics = {
        **temporal,
        "oob_score": None,
        "total_samples": len(labeled),
        "class_distribution": {
            "drinkable": int(labeled[TARGET].eq(0).sum()),
            "not_drinkable": int(labeled[TARGET].eq(1).sum()),
        },
        "feature_importance": {
            feature: int(importance) for feature, importance in zip(FEATURE_COLUMNS, model.feature_importances_)
        },
        "feature_names": FEATURE_COLUMNS,
        "dataset_years": sorted(panel["year"].unique().tolist()),
        "source_sample_counts": labeled["water_source"].value_counts().to_dict(),
        "unverified_station_years": int(panel["bis_breach"].isna().sum()),
        "label_definition": LABEL_DEFINITION,
        "model_version": MODEL_VERSION,
        "training_mode": "classifier" if labeled[TARGET].nunique() == 2 else "single_class_baseline",
        "trained_at": trained_at,
        "temporal_metrics": temporal,
        "group_cv_roc_auc": round(float(np.mean(valid_auc)), 4) if valid_auc else None,
        "group_cv_fold_roc_auc": group_auc,
    }
    bundle = {
        "model": model, "histories": histories, "feature_columns": FEATURE_COLUMNS,
        "metrics": metrics, "model_version": MODEL_VERSION, "trained_at": trained_at,
        "temporal_metrics": temporal, "group_cv_roc_auc": metrics["group_cv_roc_auc"],
    }
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=MODEL_DIR, prefix=".water-model-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            joblib.dump(bundle, stream)
        temporary.replace(MODEL_PATH)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return metrics


@lru_cache(maxsize=1)
def _load_model(modified_ns: int) -> dict:
    bundle = joblib.load(MODEL_PATH)
    if isinstance(bundle, dict) and bundle.get("model_version") == MODEL_VERSION:
        return bundle
    return {}


def _ensure_model() -> dict:
    try:
        return _load_model(MODEL_PATH.stat().st_mtime_ns)
    except (OSError, EOFError, ValueError, ImportError, AttributeError, TypeError):
        return {}


def warm_up_model() -> None:
    _ensure_model()


def _build_parameter_status(parameter: str, value: float | None) -> dict[str, Any]:
    guideline = PARAMETER_GUIDELINES[parameter]
    status = "unknown"
    message = "No data available for this parameter."

    ideal_min = guideline.get("ideal_min")
    ideal_max = guideline.get("ideal_max")
    critical_min = guideline.get("critical_min", ideal_min)
    critical_max = guideline.get("critical_max", ideal_max)

    if value is not None:
        if critical_min is not None and value < critical_min:
            status = "critical"
            message = f"Below the critical lower bound of {critical_min} {guideline['unit']}".strip()
        elif critical_max is not None and value > critical_max:
            status = "critical"
            message = f"Above the critical upper bound of {critical_max} {guideline['unit']}".strip()
        elif ideal_min is not None and value < ideal_min:
            status = "caution"
            message = f"Below the desirable lower bound of {ideal_min} {guideline['unit']}".strip()
        elif ideal_max is not None and value > ideal_max:
            status = "caution"
            message = f"Above the desirable upper bound of {ideal_max} {guideline['unit']}".strip()
        else:
            status = "normal"
            message = "Within the desirable monitoring range."

    return {
        "param": parameter,
        "label": guideline["label"],
        "unit": guideline["unit"],
        "value": value,
        "status": status,
        "ideal_min": ideal_min,
        "ideal_max": ideal_max,
        "critical_min": critical_min,
        "critical_max": critical_max,
        "message": message,
    }


def _build_recommendations(statuses: list[dict[str, Any]], prediction: str) -> list[str]:
    recommendations: list[str] = []
    status_map = {item["param"]: item for item in statuses}

    if status_map.get("tds", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Use RO or multi-stage filtration to reduce dissolved solids before drinking.")
    if status_map.get("fluoride", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Use activated alumina or RO treatment to reduce fluoride exposure.")
    if status_map.get("arsenic", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Avoid untreated use and prefer certified arsenic-removal filtration immediately.")
    if status_map.get("nitrate", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Avoid giving this water untreated to infants and use low-nitrate treated water instead.")
    if status_map.get("ph", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Check pipe corrosion and neutralize the water before household consumption.")
    if status_map.get("conductivity", {}).get("status") in {"caution", "critical"}:
        recommendations.append("High mineral loading suggests blending or treatment before daily drinking use.")
    if status_map.get("bod", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Elevated organic load suggests contamination. Retest and disinfect before use.")
    if status_map.get("fecal_coliform", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Boil or UV-disinfect the water and avoid direct drinking until retested.")
    if status_map.get("total_coliform", {}).get("status") in {"caution", "critical"}:
        recommendations.append("Inspect storage and supply lines for contamination ingress and retest quickly.")

    if not recommendations and prediction == "Drinkable":
        recommendations.append("The latest monitored profile looks drinkable, but routine filtration and periodic testing are still recommended.")
    elif not recommendations:
        recommendations.append("Confirm the latest monitoring results with a recent laboratory test before drinking.")

    return recommendations


def _risk_level(drinkable_probability: float) -> str:
    not_drinkable_probability = 1.0 - drinkable_probability
    if not_drinkable_probability >= 0.8:
        return "Very High"
    if not_drinkable_probability >= 0.6:
        return "High"
    if not_drinkable_probability >= 0.35:
        return "Moderate"
    if not_drinkable_probability >= 0.2:
        return "Low"
    return "Minimal"


def _trend_direction(values: list[float | None]) -> str:
    observed = [value for value in values if value is not None]
    if len(observed) < 2:
        return "stable"

    first = observed[0]
    last = observed[-1]
    baseline = max(abs(first), 1.0)
    change_pct = ((last - first) / baseline) * 100
    if abs(change_pct) < 5:
        return "stable"
    return "up" if last > first else "down"


def _shap_drivers(model: LGBMClassifier, features: pd.DataFrame) -> list[dict]:
    from shap import TreeExplainer

    values = TreeExplainer(model.booster_)(features).values
    if values.ndim == 3:
        values = values[:, :, 1]
    strongest = sorted(zip(features.columns, values[0]), key=lambda item: abs(item[1]), reverse=True)[:3]
    return [
        {"feature": feature, "impact": float(impact), "direction": "increases_risk" if impact > 0 else "decreases_risk"}
        for feature, impact in strongest
        if impact != 0
    ]


def _deterioration_forecast(latest: pd.DataFrame, bundle: dict) -> tuple[float | None, list[dict], str | None]:
    if not bundle:
        return None, [], None
    model = bundle["model"]
    if len(model.classes_) == 1:
        return float(model.classes_[0]), [], None
    features = _features(latest, bundle["histories"])
    probabilities = _probabilities(model, features)
    highest = int(probabilities.argmax())
    return (
        float(probabilities[highest]),
        _shap_drivers(model, features.iloc[[highest]]),
        latest.iloc[highest]["station_code"],
    )


def _build_prediction(selection: dict) -> dict | None:
    frame = selection["frame"]
    panel = build_station_panel(frame)
    if panel.empty:
        return None

    latest_year = int(panel["year"].max())
    latest = panel[panel["year"].eq(latest_year)]
    latest_frame = frame[frame["Year"].eq(latest_year)]
    assessment = [_bis_assessment(row) for row in latest.to_dict("records")]
    tested_values = {}
    untested = set()
    for findings, readings in assessment:
        untested.update(findings["untested_critical_params"])
        for parameter in findings["violations"]:
            tested_values[parameter] = readings[parameter]

    bis_status = "not_drinkable" if tested_values else "unverified" if untested else "drinkable"
    drinkable = bis_status == "drinkable"
    prediction = "Drinkable" if drinkable else "Not Drinkable"
    bundle = {}
    try:
        bundle = _ensure_model()
        probability, drivers, risk_station = _deterioration_forecast(latest, bundle)
        model_status = bundle.get("metrics", {}).get("training_mode", "classifier") if bundle else "unavailable"
    except Exception:
        logger.exception("Water deterioration forecast failed.")
        probability, drivers, risk_station, model_status = None, [], None, "unavailable"

    mean_parameters = latest[PARAM_NAMES].mean()
    parameters = {parameter: _safe_float(mean_parameters[parameter]) for parameter in PARAM_NAMES}
    statuses = [
        _build_parameter_status(parameter, tested_values.get(parameter, parameters[parameter]))
        for parameter in PARAM_NAMES
    ]
    violations = [status for status in statuses if status["param"] in tested_values]
    recommendations = _build_recommendations(statuses, prediction)
    if untested:
        recommendations.insert(0, "Confirm the untested critical parameters with a recent laboratory test before drinking.")

    matched_station = selection.get("matched_station")
    matched_station_payload = None
    if matched_station:
        matched_station_payload = {
            "id": matched_station["id"],
            "code": matched_station.get("code"),
            "name": matched_station["name"],
        }
        if matched_station.get("coordinate_source"):
            matched_station_payload["coordinate_source"] = matched_station["coordinate_source"]

    return {
        "state": selection["state"],
        "scope": selection["scope"],
        "matched_station": matched_station_payload,
        "matched_location": selection.get("matched_location"),
        "distance_km": selection.get("distance_km"),
        "resolved_place": selection.get("resolved_place"),
        "nearby_stations": selection.get("nearby_stations", []),
        "year": latest_year,
        "available_years": sorted(panel["year"].unique().tolist()),
        "sample_count": len(latest_frame),
        "station_count": len(latest),
        "low_sample_warning": len(latest_frame) < 5,
        "prediction": prediction,
        "drinkable": drinkable,
        "bis_status": bis_status,
        "standard": "BIS IS 10500:2012",
        "confidence": 0.0 if bis_status == "unverified" else 100.0,
        "drinkable_probability": 100.0 if drinkable else 0.0,
        "not_drinkable_probability": 100.0 if bis_status == "not_drinkable" else 0.0,
        "risk_level": _risk_level(1 - probability) if model_status == "classifier" and probability is not None else "Unknown",
        "parameters": parameters,
        "reported_nitrate_nitrite_as_n": _safe_float(latest["nitrate_nitrite_as_n"].mean()),
        "parameter_statuses": statuses,
        "violations": violations,
        "bis_violations": sorted(tested_values),
        "untested_critical_params": sorted(untested),
        "deterioration_risk_prob": probability,
        "deterioration_model_status": model_status,
        "deterioration_station_id": risk_station,
        "shap_impact_units": "log_odds",
        "shap_drivers": drivers,
        "recommendations": recommendations,
        "model_version": bundle.get("model_version", MODEL_VERSION),
    }


def predict_for_state(
    state: str,
    location: str | None = None,
    station_id: str | None = None,
) -> dict | None:
    selection = select_records(state, station_id=station_id, location=location)
    if not selection or selection["frame"].empty:
        return None
    return _build_prediction(selection)


def _build_trends(selection: dict) -> dict | None:
    frame = selection["frame"]
    if frame.empty:
        return None

    years = sorted(int(year) for year in frame["Year"].dropna().astype(int).unique().tolist())
    parameter_series: dict[str, list[float | None]] = {parameter: [] for parameter in PARAM_NAMES}
    sample_counts: dict[str, int] = {}

    for year in years:
        year_frame = frame[frame["Year"] == year]
        sample_counts[str(year)] = int(len(year_frame))
        for parameter, column in PARAMETER_COLUMN_MAP.items():
            value = _safe_float(year_frame[column].mean()) if column in year_frame.columns else None
            parameter_series[parameter].append(value)

    overview = {}
    for parameter, values in parameter_series.items():
        observed = [value for value in values if value is not None]
        latest = observed[-1] if observed else None
        first = observed[0] if observed else None
        overview[parameter] = {
            "latest": latest,
            "first": first,
            "change": round((latest - first), 4) if latest is not None and first is not None else None,
            "direction": _trend_direction(values),
        }

    matched_station = selection.get("matched_station")
    matched_station_payload = None
    if matched_station:
        matched_station_payload = {
            "id": matched_station["id"],
            "code": matched_station.get("code"),
            "name": matched_station["name"],
        }

    return {
        "state": selection["state"],
        "scope": selection["scope"],
        "matched_station": matched_station_payload,
        "matched_location": selection.get("matched_location"),
        "distance_km": selection.get("distance_km"),
        "resolved_place": selection.get("resolved_place"),
        "nearby_stations": selection.get("nearby_stations", []),
        "years": years,
        "parameters": parameter_series,
        "sample_counts": sample_counts,
        "overview": overview,
    }


def get_trends(
    state: str,
    location: str | None = None,
    station_id: str | None = None,
) -> dict | None:
    selection = select_records(state, station_id=station_id, location=location)
    if not selection or selection["frame"].empty:
        return None
    return _build_trends(selection)


def get_nearby_insights(lat: float, lon: float) -> dict | None:
    selection = select_records_by_coordinates(lat, lon)
    if not selection or selection["frame"].empty:
        return None

    prediction = _build_prediction(selection)
    trends = _build_trends(selection)
    if not prediction or not trends:
        return None

    return {
        "resolved_place": selection.get("resolved_place"),
        "prediction": prediction,
        "trends": trends,
    }


def get_metrics() -> dict:
    bundle = _ensure_model()
    if not bundle:
        return {"error": "Model is unavailable."}
    return dict(bundle.get("metrics") or {})
