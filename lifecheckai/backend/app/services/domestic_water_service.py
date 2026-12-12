import json
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from threading import Lock
from typing import Literal

import joblib
import numpy as np
import pandas as pd
from sklearn.neighbors import BallTree

from ..models.domestic_water import (
    DomesticWaterImpactResponse, ForecastMethod, HydrogeologyContext, Parameter,
    ParameterForecast, ParameterReading, ShapDriver, StationProvenance, SurfaceRiverContext,
)
from ..utils.domestic_water_rules import UNIT, URANIUM_NOTE, assess_use_cases, recommended_treatment

BACKEND = Path(__file__).resolve().parents[2]
DATA = BACKEND / "data"
MODELS = BACKEND / "models"
RADIUS_KM = 6371.0088
INDIA_TIME = timezone(timedelta(hours=5, minutes=30))
TARGETS: tuple[Parameter, ...] = ("hardness", "tds", "chloride", "ph", "iron", "sulphate", "alkalinity")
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
        frame = source.read(columns=[name for name in fields if name in available]).to_pandas()
    for field in fields:
        if field not in available:
            frame[field] = np.nan
    valid = frame["lat"].between(6, 38) & frame["lon"].between(68, 98)
    return frame.loc[valid].reset_index(drop=True)


def spatial_tree(frame: pd.DataFrame) -> BallTree:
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
) -> dict[Parameter, ParameterReading]:
    eligible = np.arange(len(km)) == 0 if confidence == "low" else km <= 30
    result = {}
    for parameter, unit in UNIT.items():
        values = neighbors[parameter].to_numpy(dtype=float, na_value=np.nan)
        valid = np.isfinite(values) & eligible
        value = weighted(values[valid], km[valid]) if valid.any() else None
        basis = "unavailable" if value is None else "nearest_station" if confidence == "low" else "local_idw"
        result[parameter] = ParameterReading(
            unit=unit, value=value, basis=basis, stations_used=int(valid.sum()),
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
        self.histories = {target: ForecastHistory(annual, target) for target in self.estimators}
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
    ) -> dict[Parameter, ParameterForecast]:
        now = datetime.now(INDIA_TIME)
        year = now.year + 1
        common = {
            "lat": lat, "lon": lon, "aquifer_pas_code": aquifer_code, "aquifer_mas_name": station.aquifer_mas_name,
            "state": station.state, "month": now.month, "is_post_monsoon": int(now.month >= 10),
            "latest_gwl_m": station.latest_gwl_m, "gwl_depletion_slope_m_per_yr": station.gwl_depletion_slope_m_per_yr,
        }
        nearby_id = self.station_ids.get(station.station_key) if station.distance_km <= 15 else None
        result = {}
        for target in TARGETS:
            history = self.histories.get(target)
            station_id = nearby_id
            history_distance = None
            if target == "iron" and history is not None:
                station_id, history_distance = history.local_history(point)
            method, note = forecast_gate(target, self.benchmarks.get(target, {}), history_distance)
            if method == "lightgbm_1yr" and history is not None:
                features = common | history.lags(station_id, target, year)
                features["idw5_other_stations"] = history.idw(point, station_id)
                for field, lookup in self.covariate_lags.items():
                    features[f"lag1_{field}"] = lookup.get(station_id)
                result[target] = self.predict(target, features, year, current[target])
            else:
                result[target] = ParameterForecast(
                    forecast_method=method, forecast_note=note, forecast_year=year, unit=UNIT[target],
                    value=current[target] if method == "persistence_fallback" else None,
                )
        return result

    def predict(self, target: Parameter, features: dict, year: int, measured: float | None) -> ParameterForecast:
        entry = self.estimators[target]
        intervals = entry["transformed_signed_residual_quantiles"]
        by_history = "with_lag" if features.get("lag1_val") is not None else "without_lag"
        quantiles = intervals.get(by_history, intervals.get("overall"))
        if not quantiles:
            return ParameterForecast(
                forecast_method="persistence_fallback", forecast_note="A validated uncertainty interval is unavailable.",
                forecast_year=year, value=measured, unit=UNIT[target],
            )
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
        bounds = [estimate, estimate + quantiles["p10"], estimate + quantiles["p90"]]
        value, low, high = (
            np.clip(bounds, 0, 14) if entry["target_transform"] == "identity" else np.maximum(np.expm1(bounds), 0)
        )
        return ParameterForecast(
            forecast_method="lightgbm_1yr", forecast_note="The interval uses empirical temporal-holdout residuals.",
            forecast_year=year, value=float(value), unit=UNIT[target], p10=float(low), p90=float(high), shap_drivers=drivers,
        )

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
        readings = observed_readings(neighbors, km, confidence)
        current = {name: item.value for name, item in readings.items()}
        forecasts = self.forecasts(point, station, aquifer_code, current, lat, lon)
        future = current | {name: forecast.value for name, forecast in forecasts.items() if forecast.value is not None}
        return DomesticWaterImpactResponse(
            latitude=lat, longitude=lon, city=city,
            nearest_station_km=distance, spatial_confidence=confidence, station=station, hydrogeology=hydro,
            readings=readings, forecasts=forecasts, current_conditions=assess_use_cases(current),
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


def get_domestic_impact(lat: float, lon: float, city: str | None = None) -> DomesticWaterImpactResponse:
    try:
        with _LOAD_LOCK:
            store = load_store()
    except (OSError, ValueError, KeyError) as error:
        raise DomesticWaterUnavailable("Groundwater monitoring data or forecasts are unavailable.") from error
    return store.impact(lat, lon, city)
