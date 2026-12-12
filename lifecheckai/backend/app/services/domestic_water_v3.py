import numpy as np
import pandas as pd

from ..models.domestic_water import ExceedanceProbability, ShapDriver
from .domestic_water_features import EXCEEDANCE, ION_FEATURES, SPATIAL_FIELDS, Neighbors, SpatialHistory, ion_features


def model_row(entry, features):
    values = []
    for field in entry["features"]:
        value = features.get(field)
        if field in entry["categories"]:
            categories = entry["categories"][field]
            value = categories.index(value) if value in categories else None
        values.append(np.nan if value is None else value)
    return np.array([values], dtype="float32")


def raw(values, target):
    return np.clip(values, 0, 14) if target == "ph" else np.maximum(np.expm1(values), 0)


def conformal_bounds(lower, upper, adjustment, point, target):
    low, high = raw([min(lower, upper) - adjustment, max(lower, upper) + adjustment], target)
    return min(float(low), point), max(float(high), point)


class DomesticWaterV3:
    def __init__(self, bundle, annual):
        self.point = bundle["point"]
        self.classifiers = bundle["classifier"]
        self.intervals = bundle["cqr"]
        targets = self.point.keys() | self.classifiers.keys() | self.intervals.keys()
        reference = ion_features(annual.merge(
            bundle["reference"], on=["station_id", "year"], sort=False, validate="one_to_one",
        ))
        covariates = {field: Neighbors(reference, field) for field in SPATIAL_FIELDS}
        self.spatial = {target: SpatialHistory(reference, target, covariates) for target in targets}
        self.ions = reference.drop_duplicates("station_id", keep="last").set_index("station_id")[list(ION_FEATURES)]

    def input(self, target, common, lags, station_id):
        point = pd.DataFrame([{
            "lat": common["lat"], "lon": common["lon"], "aquifer_pas_code": common["aquifer_pas_code"],
            "station_id": -1 if station_id is None else station_id,
        }])
        features = common | self.spatial[target].features(point).iloc[0].to_dict() | lags
        if station_id in self.ions.index:
            features.update({f"lag1_{key}": value for key, value in self.ions.loc[station_id].items()})
        if features.get("lag1_ec") is not None:
            features["lag1_implied_tds"] = 0.64 * features["lag1_ec"]
        if features.get("lag1_val") is not None:
            features["lag1_minus_neighbor_delta"] = features["lag1_val"] - features["idw_50km"]
        return features

    def exceedance(self, target, features, evidence_mode):
        entry = self.classifiers[target]
        score = entry["model"].booster_.predict(model_row(entry, features), num_threads=1)
        if entry["method"] == "isotonic":
            calibrated = entry["calibration"].predict(score)[0]
        else:
            clipped = np.clip(score, 1e-6, 1 - 1e-6)
            logit = np.log(clipped / (1 - clipped)).reshape(-1, 1)
            calibrated = entry["calibration"].predict_proba(logit)[0, 1]
        key, threshold, label = EXCEEDANCE[target]
        return key, ExceedanceProbability(
            probability=float(calibrated), threshold_mg_l=threshold, label=label, evidence_mode=evidence_mode,
        )

    def estimate(self, target, features):
        lag = features.get("lag1_val")
        regime = "monitored_residual" if lag is not None else "spatial_rfsi"
        entry = self.point[target][regime]
        booster = entry["model"].booster_
        row = model_row(entry, features)
        drivers = []
        if target in {"hardness", "tds"}:
            contributions = booster.predict(row, pred_contrib=True, num_threads=1)[0]
            estimate = float(contributions.sum())
            ranking = np.argsort(-np.abs(contributions[:-1]), kind="stable")[:3]
            drivers = [
                ShapDriver(feature=entry["features"][i], impact=float(contributions[i]),
                           direction="increases_estimate" if contributions[i] > 0 else "decreases_estimate")
                for i in ranking if contributions[i] != 0
            ]
        else:
            estimate = float(booster.predict(row, num_threads=1)[0])
        if lag is not None:
            estimate += lag if target == "ph" else np.log1p(lag)
        return estimate, regime, drivers

    def bounds(self, target, features, point):
        entries = self.intervals[target]
        lower, upper = (
            float(entry["model"].booster_.predict(model_row(entry, features), num_threads=1)[0])
            for entry in (entries["low"], entries["high"])
        )
        return conformal_bounds(lower, upper, entries["adjustment"], point, target)
