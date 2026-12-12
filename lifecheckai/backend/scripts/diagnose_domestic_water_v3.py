import argparse
import json
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupKFold

from lifecheckai.backend.app.services.domestic_water_features import Neighbors, idw
from lifecheckai.backend.scripts import benchmark_domestic_water_v3 as experiment
from lifecheckai.backend.scripts import train_domestic_water_models as v2


def ec_anchor(x):
    ec = x.get("lag1_ec", x["idw_ec"]).fillna(x["idw_ec"])
    return np.log1p(0.64 * ec.fillna(0).clip(lower=0))


def anchored_fit(x, observed, objective):
    return experiment.fit(x, np.log1p(observed) - ec_anchor(x), objective=objective)


def anchored_predict(entry, x):
    return experiment.raw(experiment.predict(entry, x) + ec_anchor(x), "tds")


def residual_reference(training, reference, target, objective):
    parts = []
    for fit_indices, held_indices in GroupKFold(n_splits=2).split(training, groups=training["district_group"]):
        fitted, held = training.iloc[fit_indices], training.iloc[held_indices]
        fitted = fitted.loc[fitted["year"].lt(v2.CUTOFF)]
        cal = held.loc[held["year"].eq(v2.CUTOFF)]
        if fitted.empty or cal.empty:
            continue
        source = reference.loc[reference["year"].lt(v2.CUTOFF) & ~reference["district_group"].isin(held["district_group"])]
        annual = experiment.history(source)
        x = experiment.features(fitted, annual, target, False)
        test = experiment.features(cal, annual, target, False)
        model = experiment.fit(x, v2.transform(fitted[target], target), objective=objective)
        residuals = v2.transform(cal[target], target) - experiment.predict(model, test)
        parts.append(cal.assign(residual=residuals))
    records = pd.concat(parts) if parts else training.iloc[:0].assign(residual=np.nan)
    return records.groupby("station_id", as_index=False).agg(
        lat=("lat", "last"), lon=("lon", "last"), aquifer_pas_code=("aquifer_pas_code", "last"),
        residual=("residual", "median"),
    )


def residual_correction(reference, rows):
    coordinates = np.radians(rows[["lat", "lon"]].to_numpy())
    station_ids = rows["station_id"].to_numpy()
    values, distances = Neighbors(reference, "residual").query(coordinates, station_ids)
    result = np.nan_to_num(idw(values, distances, maximum=150)) * 50 / (50 + distances[:, 0])
    for aquifer, indices in rows.groupby("aquifer_pas_code", sort=False).indices.items():
        subset = reference.loc[reference["aquifer_pas_code"].eq(aquifer)]
        values, distances = Neighbors(subset, "residual").query(coordinates[indices], station_ids[indices])
        same = idw(values, distances, maximum=150)
        valid = np.isfinite(same)
        result[indices[valid]] = same[valid] * 50 / (50 + distances[valid, 0])
    return result


def run(panel, target, objective):
    rows = panel.loc[panel[target].notna()]
    y, pred, corrected, anchored, baseline = [], [], [], [], []
    residual_station_counts = []
    for number, (training, holdout, reference) in enumerate(experiment.district_folds(rows, panel), 1):
        print(f"{target}: residual diagnostic fold {number}/5", flush=True)
        annual = experiment.history(reference)
        x = experiment.features(training, annual, target, False)
        test = experiment.features(holdout, annual, target, False)
        model = experiment.fit(x, v2.transform(training[target], target), objective=objective)
        transformed = experiment.predict(model, test)
        points = residual_reference(training, reference, target, objective)
        residual_station_counts.append(len(points))
        y.append(holdout[target].to_numpy())
        pred.append(experiment.raw(transformed, target))
        corrected.append(experiment.raw(transformed + residual_correction(points, holdout), target))
        baseline.append(experiment.persistence(training, holdout, test, target))
        if target == "tds":
            anchored.append(anchored_predict(anchored_fit(x, training[target], objective), test))
    observed, pers = np.concatenate(y), np.concatenate(baseline)
    direct = experiment.scores(observed, np.concatenate(pred), pers)
    smoothed = experiment.scores(observed, np.concatenate(corrected), pers)
    result = {
        "direct_spatial": direct, "same_aquifer_prioritized_residual_idw": smoothed,
        "residual_beats_direct": smoothed["mae"] < direct["mae"] and smoothed["log_r2"] > direct["log_r2"],
        "residual_station_counts": residual_station_counts,
    }
    if anchored:
        result["ec_anchored_spatial"] = experiment.scores(observed, np.concatenate(anchored), pers)
        training, holdout = rows.loc[rows.year.le(v2.CUTOFF)], rows.loc[rows.year.gt(v2.CUTOFF)]
        annual = experiment.history(panel.loc[panel.year.le(v2.CUTOFF)])
        x = experiment.features(training, annual, target, False)
        test = experiment.features(holdout, annual, target, False)
        pers = experiment.persistence(training, holdout, test, target)
        direct_model = experiment.fit(x, v2.transform(training[target], target), objective=objective)
        result["direct_temporal_spatial_regime"] = experiment.scores(
            holdout[target].to_numpy(), experiment.raw(experiment.predict(direct_model, test), target), pers,
        )
        result["ec_anchored_temporal_spatial_regime"] = experiment.scores(
            holdout[target].to_numpy(), anchored_predict(anchored_fit(x, training[target], objective), test), pers,
        )
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--results", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--targets", nargs="+", choices=v2.TARGETS, required=True)
    args = parser.parse_args()
    results = json.loads(args.results.read_text(encoding="utf-8"))["targets"]
    panel, _ = v2.load_panel(experiment.EXTRA)
    diagnostics = {}
    for target in args.targets:
        diagnostics[target] = run(panel, target, results[target]["temporal"]["selected"]["spatial"])
        args.out.write_text(json.dumps(diagnostics, indent=2, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
