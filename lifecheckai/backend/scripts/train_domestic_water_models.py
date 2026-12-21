import json
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

import joblib
import numpy as np
import pandas as pd
import shap
from lightgbm import LGBMRegressor
from sklearn.metrics import mean_absolute_error, r2_score, root_mean_squared_error
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import BallTree


BACKEND = Path(__file__).resolve().parents[1]
PANEL_PATH = BACKEND / "data" / "borewell_panel.parquet"
MODEL_DIR = BACKEND / "models"
MODEL_NAME = "domestic_water_suite.joblib"
METRICS_NAME = "domestic_water_metrics.json"

TARGETS = ("hardness", "tds", "chloride", "ph", "iron", "sulphate", "alkalinity")
CATEGORIES = ("aquifer_pas_code", "aquifer_mas_name", "state")
LAGS = ("lag1_val", "lag2_val", "yoy_delta", "years_since_lag1", "lag1_ec", "lag1_ph")
GWL = {
    "prior_year_latest_gwl_m": "latest_gwl_m",
    "prior_year_gwl_depletion_slope_m_per_yr": "gwl_depletion_slope_m_per_yr",
}
BASE_FEATURES = (
    "lat", "lon", *CATEGORIES, *GWL.values(), "month", "is_post_monsoon",
)
FEATURES = (*BASE_FEATURES, *LAGS, "idw5_other_stations")
STATION_YEAR = ["station_id", "year"]
COORDINATES = ["lat", "lon"]
REFERENCE_FIELDS = (*TARGETS, "ec")
CUTOFF = 2021
SEED = 42
EARTH_RADIUS_KM = 6371.0088
ESTIMATOR_PARAMS = {
    "n_estimators": 240,
    "max_depth": 6,
    "num_leaves": 31,
    "learning_rate": 0.05,
    "min_child_samples": 25,
    "subsample": 0.85,
    "subsample_freq": 1,
    "colsample_bytree": 0.85,
    "random_state": SEED,
    "n_jobs": 4,
    "verbosity": -1,
}


def load_panel(extra_fields=()):
    fields = [
        "station_key", "state_key", "district_key", "year", "month", "sample_date",
        *COORDINATES, *CATEGORIES, *GWL, *REFERENCE_FIELDS, *extra_fields,
    ]
    panel = pd.read_parquet(PANEL_PATH, columns=fields)
    station_ids, station_keys = pd.factorize(panel["station_key"], sort=True)
    if (station_ids < 0).any():
        raise ValueError("Each observation must have a station key")
    panel["station_id"] = station_ids.astype("int32")
    panel["year"] = panel["year"].astype("int64")
    panel["district_group"] = panel["state_key"].astype("string").str.cat(
        panel["district_key"].astype("string"), sep="|",
    )
    panel["is_post_monsoon"] = panel["month"].between(10, 12).astype("int8")
    return panel.rename(columns=GWL), station_keys.astype(str).to_list()


def annual_history(rows):
    ordered = rows.sort_values("sample_date", kind="stable")
    annual = ordered.groupby(STATION_YEAR, as_index=False, observed=True).agg(
        lat=("lat", "last"), lon=("lon", "last"),
        **{field: (field, "median") for field in REFERENCE_FIELDS},
    )
    annual[[*COORDINATES, *REFERENCE_FIELDS]] = annual[[*COORDINATES, *REFERENCE_FIELDS]].astype("float32")
    return annual.sort_values("year", kind="stable", ignore_index=True)


def prior_values(rows, records):
    left = rows[STATION_YEAR].reset_index(drop=True).reset_index(names="row")
    known = records.sort_values("prior_year", kind="stable")
    matched = pd.merge_asof(
        left.sort_values("year", kind="stable"), known, left_on="year", right_on="prior_year",
        by="station_id", direction="backward", allow_exact_matches=False,
    )
    return matched.sort_values("row", kind="stable").drop(columns=["row", *STATION_YEAR]).set_axis(rows.index)


def station_lags(rows, history, target):
    readings = history[[*STATION_YEAR, target]].dropna(subset=[target]).rename(
        columns={"year": "prior_year", target: "lag1_val"},
    )
    by_station = readings.groupby("station_id", sort=False)
    readings["lag2_val"] = by_station["lag1_val"].shift()
    previous_year = by_station["prior_year"].shift()
    readings["yoy_delta"] = (readings["lag1_val"] - readings["lag2_val"]) / (
        readings["prior_year"] - previous_year
    )
    result = prior_values(rows, readings)
    result["years_since_lag1"] = rows["year"] - result.pop("prior_year")
    for parameter in ("ec", "ph"):
        column = f"lag1_{parameter}"
        readings = history[[*STATION_YEAR, parameter]].dropna(subset=[parameter]).rename(
            columns={"year": "prior_year", parameter: column},
        )
        result[column] = prior_values(rows, readings)[column]
    return result


def neighbor_idw(rows, history, target):
    result = pd.Series(np.nan, index=rows.index, name="idw5_other_stations", dtype="float32")
    measured = history.dropna(subset=[target])
    for year, batch in rows.groupby("year", sort=False):
        prior = measured.loc[measured["year"].lt(year)].drop_duplicates("station_id", keep="last")
        if prior.empty:
            continue
        tree = BallTree(np.radians(prior[COORDINATES].to_numpy(dtype=float)), metric="haversine")
        radians, neighbors = tree.query(
            np.radians(batch[COORDINATES].to_numpy(dtype=float)), k=min(len(prior), 6),
        )
        other = prior["station_id"].to_numpy()[neighbors] != batch["station_id"].to_numpy()[:, None]
        use = other & (other.cumsum(axis=1) <= 5)
        weights = np.where(use, 1 / np.maximum(radians * EARTH_RADIUS_KM, 0.1), 0)
        totals = weights.sum(axis=1)
        values = prior[target].to_numpy(dtype=float)[neighbors]
        result.loc[batch.index] = np.divide(
            (values * weights).sum(axis=1), totals,
            out=np.full(len(batch), np.nan), where=totals > 0,
        ).astype("float32")
    return result


def build_features(rows, history, target, *, use_lags=True):
    features = rows[list(BASE_FEATURES)].copy()
    lags = station_lags(rows, history, target) if use_lags else pd.DataFrame(np.nan, index=rows.index, columns=LAGS)
    features = features.join(lags).join(neighbor_idw(rows, history, target))
    return features[list(FEATURES)]


def encode(features, categories):
    encoded = features.copy()
    for name in CATEGORIES:
        values = encoded[name].astype("string")
        allowed = categories[name]
        encoded[name] = pd.Categorical(values.where(values.isin(allowed)), categories=allowed)
    numeric = [name for name in FEATURES if name not in CATEGORIES]
    encoded[numeric] = encoded[numeric].astype("float32")
    return encoded


def transform(values, target):
    return values if target == "ph" else np.log1p(values)


def inverse(values, target):
    return values if target == "ph" else np.expm1(values)


def fit_model(features, observed, target):
    categories = {name: sorted(features[name].dropna().astype(str).unique()) for name in CATEGORIES}
    inputs = encode(features, categories)
    dropout = np.random.default_rng(SEED).random(len(inputs)) < 0.25
    inputs.loc[dropout, list(LAGS)] = np.nan
    cap = float(observed.quantile(0.995))
    model = LGBMRegressor(**ESTIMATOR_PARAMS)
    model.fit(inputs, transform(observed.clip(upper=cap), target), categorical_feature=list(CATEGORIES))
    return model, categories, cap


def measurements(observed, predicted):
    return {
        "mae": float(mean_absolute_error(observed, predicted)),
        "rmse": float(root_mean_squared_error(observed, predicted)),
        "r2": float(r2_score(observed, predicted)),
    }


def baseline(training, holdout, features, target):
    medians = training.groupby("state", observed=True)[target].median()
    fallback = holdout["state"].astype("string").map(medians).astype(float)
    predictions = features["lag1_val"].fillna(fallback).fillna(training[target].median())
    return measurements(holdout[target], predictions)


def quantiles(errors):
    p10, p90 = np.quantile(errors, [0.1, 0.9])
    return {"rows": len(errors), "p10": float(p10), "p90": float(p90)}


def temporal_validation(training, holdout, history, target):
    train_features = build_features(training, history, target)
    holdout_features = build_features(holdout, history, target)
    model, categories, cap = fit_model(train_features, training[target], target)
    transformed = model.predict(encode(holdout_features, categories))
    predicted = inverse(transformed, target)
    observed = holdout[target]
    future = holdout["year"].ge(2023)
    errors = transform(observed.to_numpy(), target) - transformed
    has_lag = holdout_features["lag1_val"].notna().to_numpy()
    intervals = {"overall": quantiles(errors)}
    for label, mask in (("with_lag", has_lag), ("without_lag", ~has_lag)):
        if mask.sum() >= 20:
            intervals[label] = quantiles(errors[mask])
    result = {
        **measurements(observed, predicted),
        "train_rows": len(training), "holdout_rows": len(holdout),
        "holdout_rows_2023_plus": int(future.sum()),
        "mae_2023_plus": float(mean_absolute_error(observed[future], predicted[future])),
        "persistence": baseline(training, holdout, holdout_features, target),
        "training_target_cap": cap,
        "transformed_signed_residual_quantiles": intervals,
    }
    result["beats_persistence"] = result["mae"] < result["persistence"]["mae"]
    return result


def spatial_validation(target_rows, historical_panel, target):
    predictions = []
    observed = []
    folds = []
    groups = target_rows["district_group"]
    for fold, (fit_indices, validation_indices) in enumerate(
        GroupKFold(n_splits=5).split(target_rows, groups=groups), start=1,
    ):
        fit = target_rows.iloc[fit_indices]
        test = target_rows.iloc[validation_indices]
        validation_districts = test["district_group"].unique()
        training = fit.loc[fit["year"].le(CUTOFF)]
        validation = test.loc[test["year"].gt(CUTOFF)]
        if training.empty or len(validation) < 2:
            raise ValueError(f"{target}: insufficient dated rows in district fold {fold}")
        source = historical_panel.loc[~historical_panel["district_group"].isin(validation_districts)]
        history = annual_history(source)
        fitting = build_features(training, history, target)
        unseen = build_features(validation, history, target, use_lags=False)
        model, categories, _ = fit_model(fitting, training[target], target)
        predicted = inverse(model.predict(encode(unseen, categories)), target)
        predictions.append(predicted)
        observed.append(validation[target].to_numpy())
        folds.append({
            "fold": fold, "train_rows": len(training), "validation_rows": len(validation),
            "validation_districts": len(validation_districts),
            **measurements(validation[target], predicted),
        })
    return {**measurements(np.concatenate(observed), np.concatenate(predictions)), "folds": folds}


def importance(model):
    gains = model.booster_.feature_importance(importance_type="gain")
    ranking = sorted(zip(FEATURES, gains), key=lambda entry: entry[1], reverse=True)
    return [{"feature": name, "gain": float(gain)} for name, gain in ranking[:5]]


def inference_timings(model, example):
    start = perf_counter()
    explainer = shap.TreeExplainer(model)
    setup_ms = (perf_counter() - start) * 1000
    model.predict(example, num_threads=1)
    explainer.shap_values(example)
    prediction_ms = []
    shap_ms = []
    for _ in range(7):
        start = perf_counter()
        model.predict(example, num_threads=1)
        prediction_ms.append((perf_counter() - start) * 1000)
        start = perf_counter()
        explainer.shap_values(example)
        shap_ms.append((perf_counter() - start) * 1000)
    median_prediction_ms = float(np.median(prediction_ms))
    median_shap_ms = float(np.median(shap_ms))
    return {
        "prediction_ms": median_prediction_ms,
        "shap_ms": median_shap_ms,
        "prediction_plus_shap_ms": median_prediction_ms + median_shap_ms,
        "shap_setup_ms": setup_ms,
    }


def run_training():
    panel, station_keys = load_panel()
    historical = panel.loc[panel["year"].le(CUTOFF)]
    training_history = annual_history(historical)
    deployment_history = annual_history(panel)
    metadata = {
        "model_version": "domestic-water-v1",
        "trained_at": datetime.now(UTC).isoformat(),
        "feature_names": list(FEATURES),
        "untrained_targets": {
            "nitrate": "untrained_missing_in_source", "fluoride": "untrained_missing_in_source",
        },
        "estimator_parameters": ESTIMATOR_PARAMS,
        "temporal": {
            "train_end_year": CUTOFF, "holdout_start_year": CUTOFF + 1,
            "holdout_end_year": int(panel["year"].max()),
            "holdout_history": "Frozen at training cutoff for both station lags and neighbor IDW",
        },
        "spatial": {
            "split": "Five GroupKFold folds by normalized state and district",
            "training": "Through 2021, outside validation districts",
            "validation": "2022 onward, only validation districts, all six lag features masked",
            "aggregation": "Pooled out-of-fold sample metrics",
        },
        "groundwater_levels": {
            "source_regime": "2021–2025 CGWB quarterly groundwater level readings",
            "history": "Each model row uses previous calendar years only. Older rows have missing GWL.",
            "live_inputs": "The latest index exposes the full observed regime for later-year requests.",
        },
        "imd_rainfall": "August–December 2026 feed excluded from all training, validation and reference features",
        "lag_history": "Two previous observed station-year medians. YoY delta is their difference per elapsed year.",
        "lag_dropout_fraction": 0.25,
        "idw": "Five nearest other stations by Haversine; latest prior target-year median per eligible station; 0.1 km distance floor",
        "deployment": (
            "After validation, refit with all available years and causal features. "
            "Residual intervals are empirical signed errors from temporal validation of the earlier fit."
        ),
    }
    metrics = {}
    models = {}
    for target in TARGETS:
        target_rows = panel.loc[panel[target].notna()]
        training = target_rows.loc[target_rows["year"].le(CUTOFF)]
        holdout = target_rows.loc[target_rows["year"].gt(CUTOFF)]
        if training.empty or holdout.empty:
            raise ValueError(f"{target}: missing observations on one side of the temporal cutoff")
        print(f"Training {target}: {len(training):,} historical / {len(holdout):,} holdout rows", flush=True)
        temporal = temporal_validation(training, holdout, training_history, target)
        spatial = spatial_validation(target_rows, historical, target)
        deployment_features = build_features(target_rows, deployment_history, target)
        model, categories, cap = fit_model(deployment_features, target_rows[target], target)
        example = encode(deployment_features.iloc[[-1]], categories)
        latency = inference_timings(model, example)
        intervals = temporal["transformed_signed_residual_quantiles"]
        models[target] = {
            "model": model, "categories": categories,
            "target_transform": "identity" if target == "ph" else "log1p",
            "transformed_signed_residual_quantiles": intervals,
        }
        metrics[target] = {
            "temporal": temporal, "spatial": spatial, "deployment_rows": len(target_rows),
            "deployment_training_target_cap": cap,
            "target_transform": models[target]["target_transform"],
            "top_5_feature_importances": importance(model), "latency": latency,
        }
    bundle = {
        **metadata, "models": models, "station_keys": station_keys,
        "annual_reference": deployment_history,
    }
    return bundle, {"metadata": metadata, "parameters": metrics}


def save_artifacts(bundle, metrics):
    MODEL_DIR.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=MODEL_DIR) as build_directory:
        directory = Path(build_directory)
        model_path = directory / MODEL_NAME
        joblib.dump(bundle, model_path, compress=3)
        size = model_path.stat().st_size
        if size >= 10_000_000:
            raise ValueError(f"{MODEL_NAME} is {size:,} bytes; expected under 10 MB")
        metrics["artifact"] = {"file": MODEL_NAME, "bytes": size, "mb": size / 1_000_000}
        metrics_path = directory / METRICS_NAME
        metrics_path.write_text(json.dumps(metrics, indent=2, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        model_path.replace(MODEL_DIR / MODEL_NAME)
        metrics_path.replace(MODEL_DIR / METRICS_NAME)


def print_report(metrics):
    print("\n| Parameter | Train Rows | Holdout Rows (2022+) | Temporal MAE | Persistence MAE | Beats Baseline? | 2023+ MAE | Spatial District-CV MAE | Spatial R² |")
    print("|---|---:|---:|---:|---:|:---:|---:|---:|---:|")
    for target, item in metrics["parameters"].items():
        temporal, spatial = item["temporal"], item["spatial"]
        beats = "Yes" if temporal["beats_persistence"] else "No"
        print(
            f"| {target} | {temporal['train_rows']:,} | {temporal['holdout_rows']:,} | {temporal['mae']:.4f} | "
            f"{temporal['persistence']['mae']:.4f} | {beats} | {temporal['mae_2023_plus']:.4f} | "
            f"{spatial['mae']:.4f} | {spatial['r2']:.4f} |"
        )
    print("\n| Parameter | Temporal RMSE | Temporal R² | Inference ms | SHAP ms | Inference + SHAP ms |")
    print("|---|---:|---:|---:|---:|---:|")
    for target, item in metrics["parameters"].items():
        temporal, latency = item["temporal"], item["latency"]
        print(
            f"| {target} | {temporal['rmse']:.4f} | {temporal['r2']:.4f} | {latency['prediction_ms']:.4f} | "
            f"{latency['shap_ms']:.4f} | {latency['prediction_plus_shap_ms']:.4f} |"
        )
    total_ms = sum(item["latency"]["prediction_plus_shap_ms"] for item in metrics["parameters"].values())
    artifact = metrics["artifact"]
    print(f"\n{artifact['file']}: {artifact['mb']:.6f} MB ({artifact['bytes']:,} bytes).")
    print(f"Seven-model summed median single-row inference + SHAP: {total_ms:.4f} ms.")


def main():
    bundle, metrics = run_training()
    save_artifacts(bundle, metrics)
    print_report(metrics)


if __name__ == "__main__":
    main()
