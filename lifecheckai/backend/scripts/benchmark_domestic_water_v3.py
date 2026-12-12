import argparse
import hashlib
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from scipy.stats import spearmanr
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score, brier_score_loss, mean_absolute_error, r2_score, roc_auc_score,
)
from sklearn.model_selection import GroupKFold, StratifiedKFold

from lifecheckai.backend.app.services.domestic_water_features import EXCEEDANCE, ion_features, spatial_features
from lifecheckai.backend.scripts import train_domestic_water_models as v2


EXTRA = ("calcium", "magnesium")
LAG_IONS = ("th_stoich", "tds_ec_ratio", "ca_mg_ratio", "cl_so4_ratio", "cl_alkalinity_ratio")
CQR_TARGETS = {"hardness", "tds", "chloride", "ph"}
THRESHOLDS = {target: threshold for target, (_, threshold, _) in EXCEEDANCE.items()}
SPATIAL_OBJECTIVES = ("regression_l1", "huber", "regression")
MONITORED_OBJECTIVES = ("regression_l1", "huber")
PARAMS = v2.ESTIMATOR_PARAMS | {
    "n_estimators": 150, "min_child_samples": 40, "reg_alpha": 0.1, "reg_lambda": 2, "n_jobs": 4,
}


def history(panel):
    annual = v2.annual_history(panel)
    extra = panel.groupby(v2.STATION_YEAR, as_index=False, observed=True).agg(
        aquifer_pas_code=("aquifer_pas_code", "last"),
        **{field: (field, "median") for field in EXTRA},
    )
    return ion_features(annual.merge(extra, on=v2.STATION_YEAR, sort=False, validate="one_to_one"))


def features(rows, annual, target, use_lags):
    result = rows[list(v2.BASE_FEATURES)].join(spatial_features(rows, annual, target))
    if use_lags:
        lags = v2.station_lags(rows, annual, target)
        prior = annual[[*v2.STATION_YEAR, *LAG_IONS]].rename(
            columns={"year": "prior_year", **{item: f"lag1_{item}" for item in LAG_IONS}},
        )
        lags = lags.join(v2.prior_values(rows, prior))
        lags["lag1_implied_tds"] = 0.64 * lags["lag1_ec"]
        lags["lag1_minus_neighbor_delta"] = lags["lag1_val"] - result["idw_50km"]
        result = result.join(lags)
    return result


def fit(x, y, *, objective, **params):
    categories = {key: sorted(x[key].dropna().astype(str).unique()) for key in v2.CATEGORIES}
    model_class = LGBMClassifier if objective == "binary" else LGBMRegressor
    model = model_class(**(PARAMS | {"objective": objective} | params))
    model.fit(encode(x, categories), y, categorical_feature=list(v2.CATEGORIES))
    return {"model": model, "categories": categories, "features": list(x.columns), "objective": objective}


def encode(frame, categories):
    numeric = frame.drop(columns=list(categories)).astype("float32")
    for field, allowed in categories.items():
        values = frame[field].astype("string")
        numeric[field] = pd.Categorical(values.where(values.isin(allowed)), categories=allowed)
    return numeric.loc[:, frame.columns]


def predict(entry, x):
    data = encode(x[entry["features"]], entry["categories"])
    return entry["model"].predict(data, num_threads=4)


def probability(entry, x):
    data = encode(x[entry["features"]], entry["categories"])
    return entry["model"].predict_proba(data, num_threads=4)[:, 1]


def raw(values, target):
    return np.clip(values, 0, 14) if target == "ph" else np.maximum(np.expm1(values), 0)


def log_values(values):
    return np.log1p(np.maximum(values, 0))


def scores(y, prediction, persistence):
    positive = y > 0
    errors = np.abs(y - prediction)
    mae = float(np.mean(errors))
    pmae = float(mean_absolute_error(y, persistence))
    return {
        **v2.measurements(y, prediction), "raw_r2": float(r2_score(y, prediction)),
        "log_r2": float(r2_score(log_values(y), log_values(prediction))),
        "mdape_pct": float(np.median(errors[positive] / y[positive]) * 100) if positive.any() else None,
        "spearman_rho": float(spearmanr(y, prediction).statistic),
        "persistence_mae": pmae,
        "mae_skill_vs_persistence_pct": 100 * (1 - mae / pmae) if pmae else None,
    }


def persistence(training, rows, x, target):
    medians = training.groupby("state", observed=True)[target].median()
    regional = rows["state"].astype("string").map(medians).astype(float).fillna(training[target].median())
    if "lag1_val" in x:
        regional = x["lag1_val"].fillna(regional)
    return regional.to_numpy()


def fit_delta(x, observed, target, objective):
    mask = x["lag1_val"].notna()
    lag = v2.transform(x.loc[mask, "lag1_val"], target)
    delta = v2.transform(observed.loc[mask], target) - lag
    return fit(x.loc[mask], delta, objective=objective, boost_from_average=False)


def spatial_input(x):
    return x.drop(columns=[column for column in x if column.startswith("lag") or column in v2.LAGS])


def predict_hybrid(monitored, spatial, test, target, spatial_prediction=None):
    output = predict(spatial, test) if spatial_prediction is None else spatial_prediction.copy()
    local = test["lag1_val"].notna()
    if local.any():
        output[local] = predict(monitored, test.loc[local]) + v2.transform(test.loc[local, "lag1_val"], target)
    return raw(output, target)


def calibrator(method, p, y):
    if method == "isotonic":
        model = IsotonicRegression(out_of_bounds="clip")
        return model.fit(p, y)
    return LogisticRegression().fit(logit(p), y)


def logit(p):
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p)).reshape(-1, 1)


def calibrated(method, model, p):
    return model.predict(p) if method == "isotonic" else model.predict_proba(logit(p))[:, 1]


def classification_scores(y, p):
    bins = np.minimum((10 * p).astype(int), 9)
    ece = sum(abs(np.mean(y[bins == i]) - np.mean(p[bins == i])) * np.mean(bins == i)
              for i in range(10) if (bins == i).any())
    paired = np.unique(y).size == 2
    return {
        "roc_auc": float(roc_auc_score(y, p)) if paired else None,
        "pr_auc": float(average_precision_score(y, p)) if paired else None,
        "brier_score": float(brier_score_loss(y, p)), "ece": float(ece), "positive_rate": float(y.mean()),
    }


def fit_classifier(training, test, x, test_x, target):
    levels = (training[target].to_numpy() > THRESHOLDS[target]).astype(int)
    train = training["year"].lt(v2.CUTOFF).to_numpy()
    cal = ~train
    if min(np.bincount(levels[train], minlength=2)) < 3 or min(np.bincount(levels[cal], minlength=2)) < 3:
        return None, None
    cols = list(x.columns)
    ordered = {"nn1_val", "idw_15km", "idw_50km", "idw_150km", "same_aquifer_idw5"}
    model = fit(x.loc[train], levels[train], objective="binary",
                monotone_constraints=[1 if column in ordered else 0 for column in cols])
    p, y = probability(model, x.loc[cal]), levels[cal]
    evaluated = {}
    for method in ("sigmoid", "isotonic"):
        oof = np.empty(len(y))
        for i, j in StratifiedKFold(n_splits=3, shuffle=True, random_state=v2.SEED).split(p, y):
            oof[j] = calibrated(method, calibrator(method, p[i], y[i]), p[j])
        evaluated[method] = classification_scores(y, oof)
    method = min(evaluated, key=lambda name: (evaluated[name]["brier_score"], evaluated[name]["ece"]))
    calibration = calibrator(method, p, y)
    observed = (test[target].to_numpy() > THRESHOLDS[target]).astype(int)
    prediction = calibrated(method, calibration, probability(model, test_x))
    artifact = model | {"calibration": calibration, "method": method, "calibration_cv": evaluated}
    return (observed, prediction), artifact


def conformal_adjustment(low, high, y, nominal=0.8):
    low, high = np.minimum(low, high), np.maximum(low, high)
    residuals = np.maximum(low - y, y - high)
    rank = int(np.ceil((len(residuals) + 1) * nominal))
    if rank > len(residuals):
        raise ValueError("Insufficient calibration rows for conformal coverage")
    return float(np.partition(residuals, rank - 1)[rank - 1])


def cqr_bounds(low, high, adjustment, point, target):
    lower, upper = np.minimum(low, high) - adjustment, np.maximum(low, high) + adjustment
    return np.minimum(raw(lower, target), point), np.maximum(raw(upper, target), point)


def interval_metrics(y, low, high):
    return {
        "empirical_coverage_pct": float(np.mean((low <= y) & (y <= high)) * 100),
        "mean_interval_width": float(np.mean(high - low)),
    }


def cqr(training, holdout, x, test, old_pred, old_has_lag, target, baseline):
    pre = training["year"].lt(v2.CUTOFF)
    observed = v2.transform(training[target], target)
    bounds = [
        fit(x.loc[pre], observed.loc[pre], objective="quantile", alpha=q, n_estimators=130)
        for q in (0.10, 0.90)
    ]
    adjustment = conformal_adjustment(*(predict(model, x.loc[~pre]) for model in bounds), observed.loc[~pre])
    point = raw(old_pred, target)
    low, high = cqr_bounds(*(predict(model, test) for model in bounds), adjustment, point, target)
    quantiles = baseline["temporal"]["transformed_signed_residual_quantiles"]
    sets = [quantiles.get("with_lag", quantiles["overall"]), quantiles.get("without_lag", quantiles["overall"])]
    old_low = raw(old_pred + np.where(old_has_lag, sets[0]["p10"], sets[1]["p10"]), target)
    old_high = raw(old_pred + np.where(old_has_lag, sets[0]["p90"], sets[1]["p90"]), target)
    reference = interval_metrics(holdout[target], old_low, old_high)
    metrics = interval_metrics(holdout[target], low, high)
    metrics.update({
        "v2": reference, "nominal_coverage_pct": 80, "calibration_count": int((~pre).sum()),
        "width_reduction_pct": 100 * (1 - metrics["mean_interval_width"] / reference["mean_interval_width"]),
    })
    metrics["passes"] = metrics["empirical_coverage_pct"] >= 75 and metrics["width_reduction_pct"] >= 0
    return metrics, {"low": bounds[0], "high": bounds[1], "adjustment": adjustment}


def temporal(panel, training, holdout, target, baseline):
    source = panel.loc[panel["year"].le(v2.CUTOFF)]
    annual = history(source)
    train = features(training, annual, target, True)
    test = features(holdout, annual, target, True)
    older, cal = training["year"].lt(v2.CUTOFF), training["year"].eq(v2.CUTOFF)
    spatial_train = spatial_input(train)
    tuning = {"spatial": {}, "monitored": {}}
    for objective in SPATIAL_OBJECTIVES:
        entry = fit(spatial_train.loc[older], v2.transform(training.loc[older, target], target), objective=objective)
        tuning["spatial"][objective] = float(mean_absolute_error(
            training.loc[cal, target], raw(predict(entry, spatial_train.loc[cal]), target),
        ))
    local = cal & train["lag1_val"].notna()
    for objective in MONITORED_OBJECTIVES:
        delta = fit_delta(train.loc[older], training.loc[older, target], target, objective)
        prediction = raw(predict(delta, train.loc[local]) + v2.transform(train.loc[local, "lag1_val"], target), target)
        tuning["monitored"][objective] = float(mean_absolute_error(training.loc[local, target], prediction))
    selected = {mode: min(values, key=values.get) for mode, values in tuning.items()}
    monitored = fit_delta(train, training[target], target, selected["monitored"])
    spatial = fit(spatial_train, v2.transform(training[target], target), objective=selected["spatial"])
    y = holdout[target].to_numpy()
    prediction = predict_hybrid(monitored, spatial, test, target)
    metrics = scores(y, prediction, persistence(training, holdout, test, target))
    metrics.update({"train_rows": len(training), "holdout_rows": len(holdout), "tuning_2021_mae": tuning, "selected": selected})
    result, classifier = (None, None)
    if target in THRESHOLDS:
        result, classifier = fit_classifier(training, holdout, spatial_train, spatial_input(test), target)
    interval, quantiles = (None, None)
    if target in CQR_TARGETS:
        base_history = v2.annual_history(source)
        old_x = v2.build_features(training, base_history, target)
        old_test = v2.build_features(holdout, base_history, target)
        replay, categories, _ = v2.fit_model(old_x, training[target], target)
        old_prediction = replay.predict(v2.encode(old_test, categories))
        interval, quantiles = cqr(training, holdout, train, test, old_prediction,
                                  old_test["lag1_val"].notna(), target, baseline)
    return metrics, result, classifier, interval, quantiles


def district_folds(rows, panel):
    for train, test in GroupKFold(n_splits=5).split(rows, groups=rows["district_group"]):
        training = rows.iloc[train]
        holdout = rows.iloc[test]
        districts = holdout["district_group"].unique()
        allowed = panel.loc[panel["year"].le(v2.CUTOFF) & ~panel["district_group"].isin(districts)]
        yield training.loc[training["year"].le(v2.CUTOFF)], holdout.loc[holdout["year"].gt(v2.CUTOFF)], allowed


def spatial_validation(rows, panel, target, objective):
    observed, predictions, baseline, class_observed, class_predictions = [], [], [], [], []
    folds = []
    for training, holdout, reference in district_folds(rows, panel):
        annual = history(reference)
        x = features(training, annual, target, False)
        test = features(holdout, annual, target, False)
        fitted = fit(x, v2.transform(training[target], target), objective=objective)
        prediction = raw(predict(fitted, test), target)
        y = holdout[target].to_numpy()
        p = persistence(training, holdout, test, target)
        baseline.append(p)
        observed.append(y)
        predictions.append(prediction)
        folds.append(scores(y, prediction, p) | {"test_rows": len(holdout), "training_rows": len(training)})
        if target in THRESHOLDS:
            result, _ = fit_classifier(training, holdout, x, test, target)
            if result is not None:
                labels, probabilities = result
                class_observed.append(labels)
                class_predictions.append(probabilities)
    metrics = scores(np.concatenate(observed), np.concatenate(predictions), np.concatenate(baseline))
    classification = None
    if len(class_observed) == len(folds):
        classification = classification_scores(np.concatenate(class_observed), np.concatenate(class_predictions))
    return metrics | {"folds": folds}, classification


def probability_passes(temporal_score, spatial_score, training_rate):
    return all(
        score is not None and score["roc_auc"] is not None and score["roc_auc"] >= 0.65
        and score["ece"] <= 0.10
        and score["brier_score"] <= (
            score["positive_rate"] * (1 - training_rate) ** 2 + (1 - score["positive_rate"]) * training_rate ** 2
        )
        for score in (temporal_score, spatial_score)
    )


def run(baseline_path, destination, targets, spatial_results=None):
    encoded = baseline_path.read_bytes()
    frozen = json.loads(encoded)
    panel, _ = v2.load_panel(EXTRA)
    results = {"baseline_sha256": hashlib.sha256(encoded).hexdigest(), "targets": {}}
    candidates = {"point": {}, "classifier": {}, "cqr": {}}
    for target in targets:
        rows = panel.loc[panel[target].notna()]
        training, holdout = rows.loc[rows["year"].le(v2.CUTOFF)].copy(), rows.loc[rows["year"].gt(v2.CUTOFF)]
        original = frozen["parameters"][target]
        print(f"{target}: {len(training):,} train, {len(holdout):,} holdout", flush=True)
        assert len(holdout) == original["temporal"]["holdout_rows"]
        metric, labels, classifier, interval, quantiles = temporal(panel, training, holdout, target, original)
        if spatial_results:
            prior = spatial_results["targets"][target]
            if prior["temporal"]["selected"]["spatial"] != metric["selected"]["spatial"]:
                raise ValueError(f"Spatial objective changed for {target}; rerun district CV")
            spatial = prior["spatial"]
            spatial_class = (prior["classifier"] or {}).get("spatial")
        else:
            spatial, spatial_class = spatial_validation(rows, panel, target, metric["selected"]["spatial"])
        if [fold["test_rows"] for fold in spatial["folds"]] != [
            fold["validation_rows"] for fold in original["spatial"]["folds"]
        ]:
            raise ValueError(f"District validation sample counts changed for {target}")
        point_pass = (
            metric["mae"] <= original["temporal"]["mae"] and spatial["mae"] <= original["spatial"]["mae"]
            and metric["mae"] < original["temporal"]["persistence"]["mae"]
            and spatial["raw_r2"] > 0
        )
        classification = None
        if labels is not None:
            temp_class = classification_scores(*labels)
            rate = float((training.loc[training["year"].lt(v2.CUTOFF), target] > THRESHOLDS[target]).mean())
            passed = probability_passes(temp_class, spatial_class, rate)
            classification = {
                "threshold": THRESHOLDS[target], "temporal": temp_class, "spatial": spatial_class,
                "calibration": classifier["method"], "calibration_cv": classifier["calibration_cv"],
                "passes": passed,
            }
            if passed:
                candidates["classifier"][target] = classifier
        if interval is not None and interval["passes"]:
            candidates["cqr"][target] = quantiles
        results["targets"][target] = {
            "temporal": metric, "spatial": spatial, "point_pass": point_pass,
            "delta_vs_v2_pct": 100 * (metric["mae"] / original["temporal"]["mae"] - 1),
            "classifier": classification, "cqr": interval,
        }
        destination.mkdir(parents=True, exist_ok=True)
        (destination / "results.json").write_text(json.dumps(results, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        joblib.dump(candidates, destination / "candidates.joblib", compress=3)
        print(f"{target}: temporal {metric['mae']:.4f}, spatial {spatial['mae']:.4f}, point passes {point_pass}", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--targets", nargs="+", choices=v2.TARGETS, default=v2.TARGETS)
    parser.add_argument("--reuse-spatial", type=Path)
    args = parser.parse_args()
    spatial = json.loads(args.reuse_spatial.read_text(encoding="utf-8")) if args.reuse_spatial else None
    if spatial and hashlib.sha256(args.baseline.read_bytes()).hexdigest() != spatial["baseline_sha256"]:
        raise ValueError("Spatial results were generated against a different v2 baseline")
    run(args.baseline, args.out, args.targets, spatial)


if __name__ == "__main__":
    main()
