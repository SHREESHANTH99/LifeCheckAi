import numpy as np
import pandas as pd


COORDINATES = ["lat", "lon"]
AQUIFER = "aquifer_pas_code"
RADIUS_KM = 6371.0088
NEIGHBORS = 8
RADII_KM = (15, 50, 150)
ROTATIONS = (30, 45, 60)
ION_FIELDS = ("calcium", "magnesium", "tds", "ec", "chloride", "sulphate", "alkalinity")
ION_FEATURES = ("th_stoich", "tds_ec_ratio", "ca_mg_ratio", "cl_so4_ratio", "cl_alkalinity_ratio")
SPATIAL_FIELDS = ("th_stoich", "ec", *ION_FEATURES[1:])
EXCEEDANCE = {
    "hardness": ("hardness_gt_200", 200, "Hardness > 200 mg/L as CaCO₃"),
    "tds": ("tds_gt_500", 500, "TDS > 500 mg/L"),
    "chloride": ("chloride_gt_250", 250, "Chloride > 250 mg/L"),
    "iron": ("iron_gt_0_3", 0.3, "Iron > 0.3 mg/L"),
}


def ratio(numerator, denominator):
    return numerator / denominator.where(denominator.gt(0))


def ion_features(frame):
    return frame.assign(
        th_stoich=2.497 * frame["calcium"] + 4.118 * frame["magnesium"],
        tds_ec_ratio=ratio(frame["tds"], frame["ec"]).clip(0.45, 0.90),
        ca_mg_ratio=ratio(frame["calcium"], frame["magnesium"]),
        cl_so4_ratio=ratio(frame["chloride"], frame["sulphate"]),
        cl_alkalinity_ratio=ratio(frame["chloride"], frame["alkalinity"]),
    )


def idw(values, km, maximum=np.inf):
    weights = np.where(np.isfinite(values) & (km <= maximum), 1 / np.maximum(km, 0.1), 0)
    totals = weights.sum(axis=1)
    return np.divide(
        (np.nan_to_num(values, nan=0) * weights).sum(axis=1), totals,
        out=np.full(len(values), np.nan), where=totals > 0,
    )


class Neighbors:
    def __init__(self, source, field):
        samples = source.dropna(subset=[field]).drop_duplicates("station_id", keep="last")
        self.ids = samples["station_id"].to_numpy()
        self.values = samples[field].to_numpy(dtype=float)
        from sklearn.neighbors import BallTree

        self.tree = BallTree(np.radians(samples[COORDINATES].to_numpy()), metric="haversine") if len(samples) else None

    def query(self, points, exclude, count=NEIGHBORS):
        values = np.full((len(points), count), np.nan)
        km = np.full_like(values, np.inf)
        if self.tree is not None:
            distance, indices = self.tree.query(points, k=min(count + 1, len(self.ids)))
            keep = self.ids[indices] != exclude[:, None]
            dest = keep.cumsum(axis=1) - 1
            row, col = np.nonzero(keep & (dest < count))
            values[row, dest[row, col]] = self.values[indices[row, col]]
            km[row, dest[row, col]] = distance[row, col] * RADIUS_KM
        return values, km


class SpatialHistory:
    def __init__(self, ordered_history, target, covariates=None):
        self.target = Neighbors(ordered_history, target)
        self.aquifers = {
            code: Neighbors(group, target)
            for code, group in ordered_history.dropna(subset=[target, AQUIFER]).groupby(AQUIFER, sort=False)
        }
        self.covariates = (
            {field: Neighbors(ordered_history, field) for field in SPATIAL_FIELDS}
            if covariates is None else covariates
        )

    def features(self, rows):
        values = self.feature_values(
            rows[COORDINATES].to_numpy(dtype=float), rows["station_id"].to_numpy(),
            rows.groupby(AQUIFER, sort=False).indices,
        )
        return pd.DataFrame(values, index=rows.index, dtype="float32")

    def feature_values(self, coordinates, exclude, aquifer_indices):
        points = np.radians(coordinates)
        values, km = self.target.query(points, exclude)
        data = {
            **{f"nn{i + 1}_val": values[:, i] for i in range(NEIGHBORS)},
            **{f"nn{i + 1}_dist_km": np.where(np.isfinite(km[:, i]), km[:, i], np.nan) for i in range(NEIGHBORS)},
            **{f"idw_{radius}km": idw(values, km, radius) for radius in RADII_KM},
        }
        present = np.isfinite(values).any(axis=1)
        iqr = np.full(len(points), np.nan)
        std = iqr.copy()
        if present.any():
            samples = values[present]
            ordered = np.sort(samples, axis=1)
            rank = (np.isfinite(samples).sum(axis=1) - 1)[None, :] * np.array([[0.25], [0.75]])
            left, right = np.floor(rank).astype(int), np.ceil(rank).astype(int)
            fraction = rank - left
            rows_with_values = np.arange(len(samples))
            q25, q75 = ordered[rows_with_values, left] * (1 - fraction) + ordered[rows_with_values, right] * fraction
            iqr[present] = q75 - q25
            std[present] = np.nanstd(samples, axis=1)
        data["neighbor_iqr"], data["neighbor_std"] = iqr, std
        same_idw = np.full(len(points), np.nan)
        same_distance = same_idw.copy()
        for code, indices in aquifer_indices.items():
            if group := self.aquifers.get(code):
                same, distances = group.query(points[indices], exclude[indices], count=5)
                same_idw[indices] = idw(same, distances)
                same_distance[indices] = np.where(np.isfinite(distances[:, 0]), distances[:, 0], np.nan)
        data["same_aquifer_idw5"], data["same_aquifer_nn1_dist_km"] = same_idw, same_distance
        for field, store in self.covariates.items():
            data[f"idw_{field}"] = idw(*store.query(points, exclude))
        for degrees in ROTATIONS:
            angle = np.radians(degrees)
            data[f"rotation_{degrees}"] = coordinates[:, 0] * np.cos(angle) + coordinates[:, 1] * np.sin(angle)
        return data


def spatial_features(rows, annual, target):
    return pd.concat(
        [SpatialHistory(annual.loc[annual["year"].lt(year)], target).features(batch)
         for year, batch in rows.groupby("year", sort=False)]
    ).reindex(rows.index)
