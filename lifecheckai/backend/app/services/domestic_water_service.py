from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import TYPE_CHECKING, Literal

import joblib
import numpy as np
import pandas as pd
if TYPE_CHECKING:
    from sklearn.neighbors import BallTree

from ..models.domestic_water import (
    DomesticWaterImpactResponse, ForecastMethod, HydrogeologyContext, Parameter,
    ParameterForecast, ParameterReading, ShapDriver, StationProvenance, SurfaceRiverContext,
)
from ..utils.domestic_water_rules import UNIT, URANIUM_NOTE, assess_use_cases, recommended_treatment
from ..utils.ttl_cache import TTLCache
from .domestic_water_v3 import DomesticWaterV3

BACKEND = Path(__file__).resolve().parents[2]
DATA = BACKEND / "data"
MODELS = BACKEND / "models"
RADIUS_KM = 6371.0088
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
TARGETS: tuple[Parameter, ...] = ("hardness", "tds", "chloride", "ph", "iron", "sulphate", "alkalinity")
SPARSE_TARGETS: tuple[Parameter, ...] = ("hardness", "tds", "iron")
COORDINATES = ["lat", "lon"]
STATION_FIELDS = [
    "station_key", "station", "district", "state", *COORDINATES, "latest_sample_date",
    "aquifer_pas_code", "aquifer_pas_name", "aquifer_mas_name", "latest_gwl_m",
    "gwl_depletion_slope_m_per_yr", "rainfall_departure_pct", "imd_date", *UNIT,
]
RIVER_FIELDS = [
    *COORDINATES, "station", "station_code", "do_min", "do_max", "bod_min", "bod_max",
    "faecal_coliform_min", "faecal_coliform_max", "water_source", "year",
]
_LOAD_LOCK = Lock()
_impact_cache = TTLCache(512, 86400)
_impact_locks = tuple(Lock() for _ in range(32))


class DomesticWaterUnavailable(Exception):
    pass


def number(value) -> float | None:
    return float(value) if pd.notna(value) and np.isfinite(value) else None


def datum(value) -> str | None:
    return str(value) if pd.notna(value) else None


def read_index(path: Path, fields: list[str], required: set[str]) -> pd.DataFrame:
    from pyarrow.parquet import ParquetFile

    with ParquetFile(path) as source:
        available = set(source.schema_arrow.names)
        if missing := required - available:
            raise ValueError(f"{path.name} lacks {sorted(missing)}")
        frame = source.read(columns=[name for name in fields if name in available], use_threads=False).to_pandas(use_threads=False)
    for field in fields:
        if field not in available:
            frame[field] = np.nan
    valid = frame["lat"].between(6, 38) & frame["lon"].between(68, 98)
    return frame.loc[valid].reset_index(drop=True)


def spatial_tree(frame: pd.DataFrame) -> BallTree:
    from sklearn.neighbors import BallTree

    return BallTree(np.radians(frame[COORDINATES].to_numpy(dtype=float)), metric="haversine")


def nearest(tree: BallTree, point: np.ndarray, k: int) -> tuple[np.ndarray, np.ndarray]:
    distance, indices = tree.query(point, k=k)
    return distance[0] * RADIUS_KM, indices[0]


def weighted(values: np.ndarray, distance: np.ndarray) -> float:
    return float(np.average(values, weights=1 / np.maximum(distance, 0.1)))


def forecast_gate(
    target: Parameter, benchmarks: dict, iron_history_distance: float | None,
) -> tuple[ForecastMethod, str]:
    if target == "alkalinity":
        return "persistence_fallback", "The alkalinity model missed persistence on temporal holdout."
    temporal = benchmarks.get("temporal", {})
    mae = temporal.get("mae")
    persistence_mae = temporal.get("persistence", {}).get("mae")
    if mae is None or persistence_mae is None or not mae < persistence_mae:
        return "persistence_fallback", "Temporal validation did not establish an improvement over persistence."
    spatial_r2 = benchmarks.get("spatial", {}).get("r2")
    if target == "iron":
        if iron_history_distance is None or iron_history_distance > 15:
            return "insufficient_local_history", "Iron has limited spatial skill and requires measured history within 15 km."
    elif spatial_r2 is None or not spatial_r2 > 0:
        return "persistence_fallback", "Spatial validation did not establish positive skill."
    return "lightgbm_1yr", "The interval uses empirical temporal-holdout residuals."


class ForecastHistory:
    def __init__(self, annual: pd.DataFrame, target: Parameter):
        samples = annual[["station_id", "year", *COORDINATES, target]].dropna(subset=[target])
        last_two = samples.groupby("station_id", sort=False).tail(2)
        previous = last_two.groupby("station_id", sort=False)[[target, "year"]].shift()
        latest = last_two.assign(previous_value=previous[target], previous_year=previous["year"])
        latest = latest.drop_duplicates("station_id", keep="last").set_index("station_id")
        self.rows = latest
        self.ids = latest.index.to_numpy()
        self.values = latest[target].to_numpy(dtype=float)
        self.tree = spatial_tree(latest) if len(latest) else None

    def local_history(self, point: np.ndarray) -> tuple[int | None, float | None]:
        if self.tree is None:
            return None, None
        distance, indices = nearest(self.tree, point, 1)
        return int(self.ids[indices[0]]), float(distance[0])

    def lags(self, station_id: int | None, target: Parameter, year: int) -> dict:
        if station_id not in self.rows.index:
            return {}
        row = self.rows.loc[station_id]
        lag1 = number(row[target])
        lag2 = number(row["previous_value"])
        return {
            "lag1_val": lag1, "lag2_val": lag2,
            "years_since_lag1": year - float(row["year"]),
            "yoy_delta": (lag1 - lag2) / (row["year"] - row["previous_year"]) if lag2 is not None else None,
        }

    def idw(self, point: np.ndarray, excluded_station: int | None) -> float | None:
        if self.tree is None:
            return None
        distance, indices = nearest(self.tree, point, min(len(self.rows), 6))
        other = self.ids[indices] != excluded_station
        return weighted(self.values[indices[other][:5]], distance[other][:5]) if other.any() else None


def observed_readings(
    neighbors: pd.DataFrame, km: np.ndarray, confidence: str,
    measured_neighbors: dict[Parameter, tuple[np.ndarray, np.ndarray]],
) -> dict[Parameter, ParameterReading]:
    result = {}
    for parameter, unit in UNIT.items():
        values = neighbors[parameter].to_numpy(dtype=float, na_value=np.nan)
        measured = np.isfinite(values)
        distances = km
        if parameter in measured_neighbors:
            values, distances = measured_neighbors[parameter]
            measured = np.isfinite(values)
        valid = measured & (distances <= (15 if parameter == "iron" else 30))
        basis = "local_idw"
        if not valid.any() and confidence == "low" and parameter != "iron" and distances is km and measured[0]:
            valid[0] = True
            basis = "nearest_station"
        value = weighted(values[valid], distances[valid]) if valid.any() else None
        result[parameter] = ParameterReading(
            unit=unit, value=value, basis=basis if value is not None else "unavailable",
            stations_used=int(valid.sum()), source_station_count=int(valid.sum()),
            source_station_distances_km=distances[valid].tolist(),
            unit_note=URANIUM_NOTE if parameter == "uranium_raw_ug_l" else None,
        )
    return result


class DomesticWaterStore:
    def __init__(self):
        self.borewells = read_index(DATA / "borewell_latest_index.parquet", STATION_FIELDS, {
            *COORDINATES, "station_key", "station", "state", "district", "latest_sample_date",
        })
        if self.borewells.empty:
            raise ValueError("No usable CGWB borewells")
        self.borewell_tree = spatial_tree(self.borewells)
        self.measured_trees = {}
        for target in SPARSE_TARGETS:
            measured = self.borewells.loc[np.isfinite(self.borewells[target]), [*COORDINATES, target]]
            if not measured.empty:
                self.measured_trees[target] = (spatial_tree(measured), measured[target].to_numpy(dtype=float))

        river = read_index(DATA / "cpcb_river_latest.parquet", RIVER_FIELDS, set(RIVER_FIELDS))
        self.river = river.loc[river["water_source"].eq("cpcb_river") & river["year"].eq(2024)].reset_index(drop=True)
        self.river_tree = spatial_tree(self.river) if len(self.river) else None

        metrics = json.loads((MODELS / "domestic_water_metrics.json").read_text(encoding="utf-8"))
        bundle = joblib.load(MODELS / "domestic_water_suite.joblib")
        self.benchmarks = metrics["parameters"]
        if any(bundle[key] != metrics["metadata"][key] for key in ("model_version", "trained_at", "feature_names")):
            raise ValueError("Domestic water model and metrics do not describe the same training run")
        self.features = bundle["feature_names"]
        self.estimators = {
            target: entry for target, entry in bundle["models"].items()
            if target != "alkalinity" and forecast_gate(target, self.benchmarks.get(target, {}), 0)[0] == "lightgbm_1yr"
        }
        self.station_ids = {key: index for index, key in enumerate(bundle["station_keys"])}
        annual = bundle["annual_reference"].sort_values("year", kind="stable")
        annual = annual.loc[annual["year"].lt(datetime.now(INDIA_TIME).year + 1)]
        promoted = bundle.get("v3")
        if promoted and promoted["benchmark_sha256"] != metrics.get("v3", {}).get("benchmark_sha256"):
            raise ValueError("Domestic water v3 models do not match their validation metrics")
        self.v3 = DomesticWaterV3(promoted, annual) if promoted else None
        history_targets = self.estimators.keys() | (self.v3.spatial.keys() if self.v3 else set())
        self.histories = {target: ForecastHistory(annual, target) for target in history_targets}
        self.covariate_lags = {
            name: annual.dropna(subset=[name]).drop_duplicates("station_id", keep="last").set_index("station_id")[name].to_dict()
            for name in ("ec", "ph")
        }

    def river_context(self, point: np.ndarray) -> SurfaceRiverContext | None:
        if self.river_tree is None:
            return None
        distance, indices = nearest(self.river_tree, point, 1)
        if distance[0] > 25:
            return None
        row = self.river.iloc[indices[0]]
        return SurfaceRiverContext(
            station_name=str(row["station"]), station_code=str(row["station_code"]), distance_km=float(distance[0]),
            dissolved_oxygen_min_mg_l=number(row["do_min"]), dissolved_oxygen_max_mg_l=number(row["do_max"]),
            bod_min_mg_l=number(row["bod_min"]), bod_max_mg_l=number(row["bod_max"]),
            fecal_coliform_min_mpn_per_100_ml=number(row["faecal_coliform_min"]),
            fecal_coliform_max_mpn_per_100_ml=number(row["faecal_coliform_max"]),
        )

    def forecasts(
        self, point: np.ndarray, station: StationProvenance, aquifer_code: str | None,
        current: dict[Parameter, float | None], lat: float, lon: float,
    ) -> tuple[dict[Parameter, ParameterForecast], dict]:
        now = datetime.now(INDIA_TIME)
        year = now.year + 1
        common = {
            "lat": lat, "lon": lon, "aquifer_pas_code": aquifer_code, "aquifer_mas_name": station.aquifer_mas_name,
            "state": station.state, "month": now.month, "is_post_monsoon": int(now.month >= 10),
            "latest_gwl_m": station.latest_gwl_m, "gwl_depletion_slope_m_per_yr": station.gwl_depletion_slope_m_per_yr,
        }
        nearby_id = self.station_ids.get(station.station_key) if station.distance_km <= 15 else None
        result = {}
        exceedance = {}
        for target in TARGETS:
            history = self.histories.get(target)
            station_id = nearby_id
            history_distance = None
            if target == "iron" and history is not None:
                station_id, history_distance = history.local_history(point)
            method, note = forecast_gate(target, self.benchmarks.get(target, {}), history_distance)
            v3_point = self.v3 is not None and target in self.v3.point
            if v3_point and (target != "iron" or (history_distance is not None and history_distance <= 15)):
                method = "lightgbm_1yr"
            if station.distance_km > 25 and target != "iron":
                method, note = "persistence_fallback", "Regional reference only. Local trends cannot be estimated."
            features = common
            has_forecast = method == "lightgbm_1yr" and history is not None
            if history is not None and (has_forecast or (self.v3 and target in self.v3.classifiers)):
                features = common | history.lags(station_id, target, year)
                for field, lookup in self.covariate_lags.items():
                    features[f"lag1_{field}"] = lookup.get(station_id)
            v3_input = None
            can_show_probability = (
                self.v3 is not None and target in self.v3.classifiers and station.distance_km <= 25
                and (target != "iron" or (history_distance is not None and history_distance <= 15))
            )
            if self.v3 is not None and (
                can_show_probability or (has_forecast and (v3_point or target in self.v3.intervals))
            ):
                v3_input = self.v3.input(target, common, features, station_id)
            if can_show_probability and self.v3 is not None:
                evidence = "local_station" if station.distance_km <= 10 else "nearby_station"
                key, value = self.v3.exceedance(target, v3_input, evidence)
                exceedance[key] = value
            if has_forecast:
                if not v3_point:
                    features["idw5_other_stations"] = history.idw(point, station_id)
                result[target] = self.predict(target, features, year, current[target], v3_input)
            else:
                result[target] = ParameterForecast(
                    forecast_method=method, forecast_note=note, forecast_year=year, unit=UNIT[target],
                    value=current[target] if method == "persistence_fallback" else None,
                    forecast_regime="persistence_fallback" if method == "persistence_fallback" else None,
                )
        return result, exceedance

    def predict(self, target: Parameter, features: dict, year: int, measured: float | None,
                v3_input: dict | None = None) -> ParameterForecast:
        if self.v3 is not None and target in self.v3.point and v3_input is not None:
            estimate, regime, drivers = self.v3.estimate(target, v3_input)
            intervals = self.v3.point[target]["empirical_intervals"]
        else:
            entry = self.estimators[target]
            intervals = entry["transformed_signed_residual_quantiles"]
            estimate, drivers = self.legacy_estimate(target, features, entry)
            regime = "legacy_v2"
        by_history = "with_lag" if features.get("lag1_val") is not None else "without_lag"
        quantiles = intervals.get(by_history, intervals.get("overall"))
        if not quantiles:
            return ParameterForecast(
                forecast_method="persistence_fallback", forecast_note="A validated uncertainty interval is unavailable.",
                forecast_year=year, value=measured, unit=UNIT[target],
                forecast_regime="persistence_fallback",
            )
        bounds = [estimate, estimate + quantiles["p10"], estimate + quantiles["p90"]]
        value, low, high = np.clip(bounds, 0, 14) if target == "ph" else np.maximum(np.expm1(bounds), 0)
        low, high = min(low, value), max(high, value)
        note = "The interval uses empirical validation residuals."
        uncertainty_method = "empirical_residual"
        if self.v3 is not None and target in self.v3.intervals and v3_input is not None:
            low, high = self.v3.bounds(target, v3_input, float(value))
            note = "The interval uses quantile models adjusted on held-out calibration data."
            uncertainty_method = "split_cqr"
        return ParameterForecast(
            forecast_method="lightgbm_1yr", forecast_note=note, forecast_regime=regime,
            uncertainty_method=uncertainty_method, forecast_year=year, value=float(value),
            unit=UNIT[target], p10=float(low), p90=float(high), shap_drivers=drivers,
        )

    def legacy_estimate(self, target, features, entry):
        categories = entry["categories"]
        values = []
        for feature in self.features:
            value = features.get(feature)
            if feature in categories:
                allowed = categories[feature]
                value = allowed.index(value) if value in allowed else None
            values.append(np.nan if value is None else value)
        row = np.array([values], dtype=np.float32)
        booster = entry["model"].booster_
        drivers = []
        if target in {"hardness", "tds"}:
            contributions = booster.predict(row, pred_contrib=True, num_threads=1)[0]
            estimate = float(contributions.sum())
            top = np.argsort(-np.abs(contributions[:-1]), kind="stable")[:3]
            drivers = [
                ShapDriver(feature=self.features[index], impact=float(contributions[index]),
                           direction="increases_estimate" if contributions[index] > 0 else "decreases_estimate")
                for index in top if contributions[index] != 0
            ]
        else:
            estimate = float(booster.predict(row, num_threads=1)[0])
        return estimate, drivers

    def impact(self, lat: float, lon: float, city: str | None) -> DomesticWaterImpactResponse:
        point = np.radians([[lat, lon]])
        km, indices = nearest(self.borewell_tree, point, min(len(self.borewells), 5))
        distance = float(km[0])
        confidence: Literal["low", "medium", "high"] = "low" if distance > 25 else "medium" if distance > 10 else "high"
        neighbors = self.borewells.iloc[indices]
        row = neighbors.iloc[0]
        station = StationProvenance(
            station_key=str(row["station_key"]), station_name=str(row["station"]),
            district=str(row["district"]), state=str(row["state"]), latitude=float(row["lat"]), longitude=float(row["lon"]),
            sample_date=row["latest_sample_date"].date(), distance_km=distance,
            aquifer_pas_name=datum(row["aquifer_pas_name"]), aquifer_mas_name=datum(row["aquifer_mas_name"]),
            latest_gwl_m=number(row["latest_gwl_m"]), gwl_depletion_slope_m_per_yr=number(row["gwl_depletion_slope_m_per_yr"]),
            rainfall_departure_pct=number(row["rainfall_departure_pct"]),
        )
        aquifer_code = datum(row["aquifer_pas_code"])
        hydro = HydrogeologyContext(
            aquifer_pas_code=aquifer_code, aquifer_pas_name=station.aquifer_pas_name, aquifer_mas_name=station.aquifer_mas_name,
            latest_gwl_m=station.latest_gwl_m, gwl_depletion_slope_m_per_yr=station.gwl_depletion_slope_m_per_yr,
            rainfall_departure_pct=station.rainfall_departure_pct,
            rainfall_as_of=row["imd_date"].date() if pd.notna(row["imd_date"]) else None,
        )
        measured_neighbors = {}
        for target, (tree, values) in self.measured_trees.items():
            if number(row[target]) is None:
                distances, measured_indices = nearest(tree, point, min(len(values), 5))
                measured_neighbors[target] = (values[measured_indices], distances)
        readings = observed_readings(neighbors, km, confidence, measured_neighbors)
        current = {name: item.value for name, item in readings.items()}
        forecasts, exceedance = self.forecasts(point, station, aquifer_code, current, lat, lon)
        future = current | {name: forecast.value for name, forecast in forecasts.items() if forecast.value is not None}
        return DomesticWaterImpactResponse(
            latitude=lat, longitude=lon, city=city, resolved_place=city, resolution_source="coordinate_input",
            nearest_station_km=distance, spatial_confidence=confidence, station=station, hydrogeology=hydro,
            coverage_mode={"low": "nearest_regional_fallback", "medium": "nearby_station", "high": "local_station"}[confidence],
            coverage_advisory=None,
            readings=readings, forecasts=forecasts, current_conditions=assess_use_cases(current),
            exceedance_probabilities=exceedance,
            future_outlook=assess_use_cases(future), recommended_treatment=recommended_treatment(current),
            nearby_surface_river=self.river_context(point),
            notes=[
                "Current conditions use historical monitoring samples. Individual parameters can come from different dates.",
                "BIS comparisons apply to tested parameters only. Confirm household chemistry and microbiology with a water test.",
                "The outlook carries the current estimate forward for readings without a forecast.",
            ],
        )


@lru_cache(maxsize=1)
def load_store() -> DomesticWaterStore:
    return DomesticWaterStore()


def prewarm_domestic_water() -> None:
    store = load_store()
    reference = store.borewells.iloc[0]
    store.impact(float(reference["lat"]), float(reference["lon"]), None)


def get_domestic_impact(
    lat: float, lon: float, city: str | None = None, place: dict | None = None,
) -> DomesticWaterImpactResponse:
    now = datetime.now(INDIA_TIME)
    key = (round(lat, 3), round(lon, 3), now.year, now.month)
    try:
        with _impact_locks[hash(key) % len(_impact_locks)]:
            report = _impact_cache.get(key)
            if report is None or (report.latitude, report.longitude) != (lat, lon):
                with _LOAD_LOCK:
                    store = load_store()
                report = store.impact(lat, lon, None)
                _impact_cache.put(key, report)
    except (OSError, ValueError, KeyError) as error:
        raise DomesticWaterUnavailable("Groundwater monitoring data or forecasts are unavailable.") from error
    label = (place or {}).get("display_name") or city or f"{lat:.3f}, {lon:.3f}"
    advisory = None
    if report.coverage_mode == "nearest_regional_fallback":
        station = report.station
        advisory = (
            f"No CGWB borewell station within 25 km of {label}. Showing the nearest verified monitoring well "
            f"{station.distance_km:.1f} km away ({station.station_name}, {station.district}, {station.state}) "
            "as a regional reference. Confirm with a local TDS and hardness test."
        )
    return report.model_copy(update={
        "city": city, "resolved_place": label, "coverage_advisory": advisory,
        "resolution_source": (place or {}).get("resolution_source", "coordinate_input"),
        "sample_age_days": max(0, (now.date() - report.station.sample_date).days),
    })
