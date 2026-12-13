import argparse
import hashlib
import json
from pathlib import Path

import joblib

from lifecheckai.backend.scripts import benchmark_domestic_water_v3 as experiment
from lifecheckai.backend.scripts import train_domestic_water_models as v2


def refit_point(rows, annual, target, selected):
    x = experiment.features(rows, annual, target, True)
    before = rows["year"].lt(v2.CUTOFF)
    calibration = rows["year"].eq(v2.CUTOFF)
    local = experiment.fit_delta(x.loc[before], rows.loc[before, target], target, selected["monitored"])
    regional = experiment.fit(
        experiment.spatial_input(x.loc[before]), v2.transform(rows.loc[before, target], target),
        objective=selected["spatial"],
    )
    calibrated_x = x.loc[calibration]
    estimate = experiment.predict_hybrid(local, regional, calibrated_x, target)
    errors = v2.transform(rows.loc[calibration, target].to_numpy(), target) - v2.transform(estimate, target)
    has_history = calibrated_x["lag1_val"].notna().to_numpy()
    intervals = {"overall": v2.quantiles(errors)}
    for kind, mask in (("with_lag", has_history), ("without_lag", ~has_history)):
        if mask.sum() >= 20:
            intervals[kind] = v2.quantiles(errors[mask])
    return {
        "monitored_residual": experiment.fit_delta(x, rows[target], target, selected["monitored"]),
        "spatial_rfsi": experiment.fit(experiment.spatial_input(x), v2.transform(rows[target], target),
                                       objective=selected["spatial"]),
        "empirical_intervals": intervals,
    }


def climatology_error(training, holdout, target):
    threshold = experiment.THRESHOLDS[target]
    rate = (training.loc[training["year"].lt(v2.CUTOFF), target] > threshold).mean()
    outcomes = holdout[target].to_numpy() > threshold
    return float(((outcomes - rate) ** 2).sum())


def verify_probability_baselines(targets, panel, candidates):
    for target in experiment.THRESHOLDS:
        classifier = targets[target]["classifier"]
        if classifier is None:
            continue
        rows = panel.loc[panel[target].notna()]
        training, holdout = rows.loc[rows.year.le(v2.CUTOFF)], rows.loc[rows.year.gt(v2.CUTOFF)]
        temporal = classifier["temporal"]
        temporal["climatology_brier_score"] = climatology_error(training, holdout, target) / len(holdout)
        spatial = classifier["spatial"]
        if spatial is not None:
            errors = sum(
                climatology_error(fit, test, target)
                for fit, test, _ in experiment.district_folds(rows, panel)
            )
            spatial["climatology_brier_score"] = errors / len(holdout)
        if target in candidates["classifier"] and (
            spatial is None
            or any(score["brier_score"] > score["climatology_brier_score"] for score in (temporal, spatial))
        ):
            classifier["passes"] = False
            candidates["classifier"].pop(target)


def package(baseline, baseline_model, run, output, diagnostics):
    frozen = baseline.read_bytes()
    metrics = json.loads(frozen)
    result_bytes = (run / "results.json").read_bytes()
    result = json.loads(result_bytes)
    targets = result["targets"]
    if set(targets) != set(v2.TARGETS) or result["baseline_sha256"] != hashlib.sha256(frozen).hexdigest():
        raise ValueError("Expected all seven results against the frozen v2 baseline")
    for target, detail in targets.items():
        original = metrics["parameters"][target]
        folds = detail["spatial"]["folds"]
        if detail["temporal"]["holdout_rows"] != original["temporal"]["holdout_rows"] or [
            (fold["training_rows"], fold["test_rows"]) for fold in folds
        ] != [(fold["train_rows"], fold["validation_rows"]) for fold in original["spatial"]["folds"]]:
            raise ValueError(f"{target} was evaluated on different samples from v2")
        for score in (detail["temporal"], detail["spatial"], *folds):
            if "skill_vs_persistence_pct" in score:
                score["mae_skill_vs_persistence_pct"] = score.pop("skill_vs_persistence_pct")
    result["diagnostics"] = {}
    for path in diagnostics:
        result["diagnostics"].update(json.loads(path.read_text(encoding="utf-8")))
    bundle = joblib.load(baseline_model)
    if any(bundle[key] != metrics["metadata"][key] for key in ("model_version", "trained_at", "feature_names")):
        raise ValueError("Mismatched v2 assets")
    candidates = joblib.load(run / "candidates.joblib")
    panel, station_keys = v2.load_panel(experiment.EXTRA)
    if station_keys != bundle["station_keys"]:
        raise ValueError("Station identifiers differ from the frozen v2 bundle")
    verify_probability_baselines(targets, panel, candidates)
    annual = experiment.history(panel)
    candidates["point"] = {
        target: refit_point(panel.loc[panel[target].notna()], annual, target, detail["temporal"]["selected"])
        for target, detail in targets.items() if detail["point_pass"]
    }
    candidates["cqr"] = {target: fit for target, fit in candidates["cqr"].items() if target not in candidates["point"]}
    candidates["reference"] = annual[["station_id", "year", "aquifer_pas_code", *experiment.EXTRA]]
    result["benchmark_sha256"] = hashlib.sha256(result_bytes).hexdigest()
    result["serving"] = {key: sorted(candidates[key]) for key in ("point", "classifier", "cqr")}
    bundle["v3"] = candidates | {"benchmark_sha256": result["benchmark_sha256"]}
    output.mkdir(parents=True, exist_ok=True)
    model_path = output / v2.MODEL_NAME
    joblib.dump(bundle, model_path, compress=3)
    size = model_path.stat().st_size
    if size > 12_000_000:
        model_path.unlink()
        raise ValueError(f"Combined v2/v3 model bundle is {size} bytes; budget is 12 MB")
    metrics["v3"] = result | {"serving_artifact_bytes": size}
    (output / v2.METRICS_NAME).write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8",
    )
    print(json.dumps(result["serving"] | {"combined_bundle_bytes": size}))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--v2-model", type=Path, required=True)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--diagnostics", type=Path, nargs="*", default=[])
    args = parser.parse_args()
    package(args.baseline, args.v2_model, args.run, args.out, args.diagnostics)


if __name__ == "__main__":
    main()
