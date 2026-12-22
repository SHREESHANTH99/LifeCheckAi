from __future__ import annotations

import hashlib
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
    CgwbHotspotSummary, DomesticWaterImpactResponse, ExceedanceProbability, ForecastMethod,
    HydrogeologyContext, IngresExtractionContext, JjmRuralSupplyContext, MineralHistoryContext,
    MineralHistoryPoint, Parameter, ParameterForecast, ParameterReading, RegionalScreeningRisk,
    ShapDriver, StationProvenance, SurfaceRiverContext,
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
GEOPHYS_STATION_FIELDS = [
    "coast_distance_km", "is_coastal_50km", "soil_ph_top", "soil_ph_sub",
    "soil_clay_g_kg", "soil_sand_g_kg", "soil_silt_g_kg", "soil_soc_dg_kg",
    "soil_cec_mmol_kg", "soil_bdod_cg_cm3", "soil_nitrogen_cg_kg",
    "elevation_m", "terrain_relief_25km_m", "local_slope_m_per_km",
    "bio01_mean_temp_c", "bio04_temp_seasonality", "bio05_max_temp_warmest_c",
    "bio12_annual_precip_mm", "bio15_precip_seasonality", "bio18_warmest_qtr_precip_mm",
    "aridity_demartonne", "imd_clim_annual_rain_mm", "imd_clim_monsoon_rain_mm",
    "imd_aridity_demartonne", "ingres_stage_of_extraction_pct", "ingres_stressed_units_pct",
]
STATION_FIELDS = [
    "station_key", "station", "district", "state", "state_key", "district_key", *COORDINATES, "latest_sample_date",
    "aquifer_pas_code", "aquifer_pas_name", "aquifer_mas_name", "latest_gwl_m",
    "gwl_depletion_slope_m_per_yr", "rainfall_departure_pct", "imd_date", *UNIT, *GEOPHYS_STATION_FIELDS,
]
RIVER_FIELDS = [
    *COORDINATES, "station", "station_code", "do_min", "do_max", "bod_min", "bod_max",
    "faecal_coliform_min", "faecal_coliform_max", "water_source", "year",
]
HOTSPOT_FIELDS = ["parameter", "unit", "bis_threshold", "district", "location", *COORDINATES, "value"]
HOTSPOT_PRIORITY = ("arsenic_ug_l", "uranium_ug_l", "fluoride", "nitrate", "lead", "iron", "manganese", "ec")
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

        hotspots_path = DATA / "cgwb_2025_hotspots.parquet"
        if hotspots_path.is_file():
            self.hotspots = read_index(hotspots_path, HOTSPOT_FIELDS, set(HOTSPOT_FIELDS))
            self.hotspot_tree = spatial_tree(self.hotspots) if len(self.hotspots) else None
        else:
            self.hotspots = pd.DataFrame(columns=HOTSPOT_FIELDS)
            self.hotspot_tree = None

        self.ingres_by_district: dict[tuple[str, str], dict] = {}
        self.ingres_state_median: dict[str, dict] = {}
        ingres_path = DATA / "ingres_district_extraction.parquet"
        if ingres_path.is_file():
            ing = pd.read_parquet(ingres_path)
            for rec in ing.to_dict(orient="records"):
                self.ingres_by_district[(str(rec["state_key"]), str(rec["district_key"]))] = rec
            for skey, grp in ing.groupby("state_key"):
                med_stage = number(grp["stage_of_extraction_pct"].median())
                med_stress = number(grp["stressed_units_pct"].median())
                cat = (
                    "Over-Exploited" if (med_stage is not None and med_stage > 100) else
                    "Critical" if (med_stage is not None and med_stage > 90) else
                    "Semi-Critical" if (med_stage is not None and med_stage > 70) else
                    "Safe" if med_stage is not None else "Unknown"
                )
                self.ingres_state_median[str(skey)] = {
                    "state": str(grp["state"].iloc[0]),
                    "stage_of_extraction_pct": med_stage,
                    "stressed_units_pct": med_stress,
                    "extraction_category": cat,
                }

        self.jjm_by_state: dict[str, dict] = {}
        self.up_microbial: dict = {}
        jjm_path = DATA / "jjm_rural_supply_context.parquet"
        if jjm_path.is_file():
            jjm = pd.read_parquet(jjm_path)
            for rec in jjm.to_dict(orient="records"):
                self.jjm_by_state[str(rec["state_key"])] = rec
        ctx_audit_path = DATA / "phase3_context_sources.audit.json"
        if ctx_audit_path.is_file():
            ctx_audit = json.loads(ctx_audit_path.read_text(encoding="utf-8"))
            self.up_microbial = (ctx_audit.get("jjm_wqmis") or {}).get("up_microbial_summary") or {}

        self.mineral_trends_by_district: dict[tuple[str, str], list[dict]] = {}
        self.mineral_trends_by_state: dict[str, list[dict]] = {}
        mineral_trends_path = DATA / "borewell_mineral_trends.parquet"
        if mineral_trends_path.is_file():
            from pyarrow.parquet import ParquetFile

            with ParquetFile(mineral_trends_path) as pf:
                mt = pf.read(use_threads=False).to_pandas(use_threads=False)
            for rec in mt.to_dict(orient="records"):
                entry = {
                    "year": int(rec["year"]),
                    "sample_count": int(rec["sample_count"]),
                    "tds": number(rec["tds"]),
                    "hardness": number(rec["hardness"]),
                    "chloride": number(rec["chloride"]),
                    "sulphate": number(rec["sulphate"]),
                    "alkalinity": number(rec["alkalinity"]),
                    "iron": number(rec["iron"]),
                    "ph": number(rec["ph"]),
                }
                if rec["scope"] == "district":
                    self.mineral_trends_by_district.setdefault(
                        (str(rec["state_key"]), str(rec["district_key"])), []
                    ).append(entry)
                else:
                    self.mineral_trends_by_state.setdefault(str(rec["state_key"]), []).append(entry)
            for rows in self.mineral_trends_by_district.values():
                rows.sort(key=lambda item: item["year"])
            for rows in self.mineral_trends_by_state.values():
                rows.sort(key=lambda item: item["year"])

        self.v4: dict | None = None
        v4_model_path = MODELS / "domestic_water_v4_suite.joblib"
        v4_metrics_path = MODELS / "domestic_water_v4_metrics.json"
        if v4_model_path.is_file() and v4_metrics_path.is_file():
            v4_meta = json.loads(v4_metrics_path.read_text(encoding="utf-8"))
            if hashlib.sha256(v4_model_path.read_bytes()).hexdigest() != v4_meta.get("artifact_sha256"):
                raise ValueError("Domestic water v4 model artifact SHA-256 mismatch")
            self.v4 = joblib.load(v4_model_path)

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

    def hotspot_context(self, point: np.ndarray, radius_km: float = 25.0) -> list[CgwbHotspotSummary]:
        if self.hotspot_tree is None:
            return []
        indices_arr, dist_arr = self.hotspot_tree.query_radius(point, r=radius_km / RADIUS_KM, return_distance=True)
        indices, dists_km = indices_arr[0], dist_arr[0] * RADIUS_KM
        if len(indices) == 0:
            return []
        subset = self.hotspots.iloc[indices].assign(dist_km=dists_km)
        summaries: list[CgwbHotspotSummary] = []
        order = {name: i for i, name in enumerate(HOTSPOT_PRIORITY)}
        for param, grp in subset.groupby("parameter", observed=True):
            param_name = str(param)
            if param_name not in order:
                continue
            nearest_row = grp.loc[grp["dist_km"].idxmin()]
            summaries.append(CgwbHotspotSummary(
                parameter=param_name,
                bis_threshold=float(nearest_row["bis_threshold"]),
                unit=str(nearest_row["unit"]),
                wells_within_25km=int(len(grp)),
                nearest_distance_km=round(float(nearest_row["dist_km"]), 2),
                nearest_location=str(nearest_row["location"]),
                nearest_district=str(nearest_row["district"]),
                nearest_value=round(float(nearest_row["value"]), 3),
                max_value_within_25km=round(float(grp["value"].max()), 3),
            ))
        summaries.sort(key=lambda item: order[item.parameter])
        return summaries

    def ingres_context(self, row: pd.Series) -> IngresExtractionContext | None:
        skey = datum(row.get("state_key")) or ""
        dkey = datum(row.get("district_key")) or ""
        hit = self.ingres_by_district.get((skey, dkey))
        if hit is not None:
            return IngresExtractionContext(
                state=str(hit["state"]),
                district=str(hit["district"]),
                match_level="district",
                stage_of_extraction_pct=round(v, 2) if (v := number(hit.get("stage_of_extraction_pct"))) is not None else None,
                extraction_category=str(hit.get("extraction_category") or "Unknown"),
                stressed_units_pct=round(v, 2) if (v := number(hit.get("stressed_units_pct"))) is not None else None,
                over_exploited_units=int(v) if (v := number(hit.get("over_exploited_units"))) is not None else None,
                critical_units=int(v) if (v := number(hit.get("critical_units"))) is not None else None,
                safe_units=int(v) if (v := number(hit.get("safe_units"))) is not None else None,
                total_assessment_units=int(v) if (v := number(hit.get("total_assessment_units"))) is not None else None,
            )
        fallback = self.ingres_state_median.get(skey)
        if fallback is not None:
            return IngresExtractionContext(
                state=fallback["state"],
                district=str(row["district"]),
                match_level="state_median",
                stage_of_extraction_pct=round(fallback["stage_of_extraction_pct"], 2) if fallback["stage_of_extraction_pct"] is not None else None,
                extraction_category=fallback["extraction_category"],
                stressed_units_pct=round(fallback["stressed_units_pct"], 2) if fallback["stressed_units_pct"] is not None else None,
            )
        return None

    def jjm_context(self, row: pd.Series) -> JjmRuralSupplyContext | None:
        skey = datum(row.get("state_key")) or ""
        rec = self.jjm_by_state.get(skey)
        if rec is None:
            return None
        up_ecoli = up_tcol = None
        if skey == "uttarpradesh" and self.up_microbial:
            up_ecoli = (self.up_microbial.get("e_coli") or {}).get("contamination_rate_pct")
            up_tcol = (self.up_microbial.get("total_coliform") or {}).get("contamination_rate_pct")
        return JjmRuralSupplyContext(
            state=str(rec["state"]),
            financial_year=str(rec["financial_year"]),
            lab_samples_tested=int(rec["lab_samples_tested"]),
            ftk_samples_tested=int(rec["ftk_samples_tested"]),
            samples_contaminated=int(rec["samples_contaminated"]),
            remedial_actions_taken=int(rec["remedial_actions_taken"]),
            contamination_rate_pct=number(rec.get("contamination_rate_pct")),
            remedial_coverage_pct=number(rec.get("remedial_coverage_pct")),
            up_ecoli_contamination_rate_pct=up_ecoli,
            up_total_coliform_contamination_rate_pct=up_tcol,
        )

    def screening_risks(self, row: pd.Series) -> dict[str, RegionalScreeningRisk]:
        if not self.v4 or not self.v4.get("screening_models"):
            return {}
        out: dict[str, RegionalScreeningRisk] = {}
        aquifer_val = datum(row.get("aquifer_pas_code"))
        for key, entry in self.v4["screening_models"].items():
            allowed = entry["aquifer_categories"]
            vals = []
            for fname in entry["feature_names"]:
                if fname == "aquifer_pas_code":
                    vals.append(allowed.index(aquifer_val) if aquifer_val in allowed else np.nan)
                else:
                    v = number(row.get(fname))
                    vals.append(np.nan if v is None else v)
            arr = np.array([vals], dtype=np.float32)
            raw_p = float(entry["model"].booster_.predict(arr, num_threads=1)[0])
            prob = float(np.clip(entry["calibrator"].predict_proba(np.array([[raw_p]]))[0, 1], 0.0, 1.0))
            band: Literal["low", "moderate", "elevated"] = (
                "elevated" if prob >= 0.35 else "moderate" if prob >= 0.15 else "low"
            )
            out[key] = RegionalScreeningRisk(
                parameter=entry["parameter"],
                label=entry["label"],
                threshold=float(entry["threshold"]),
                unit=entry["unit"],
                screening_probability=round(prob, 4),
                risk_band=band,
                district_cv_roc_auc=float(entry["district_cv_roc_auc"]),
                top_drivers=list(entry["top_drivers"]),
            )
        return out

    def forecasts(
        self, point: np.ndarray, station: StationProvenance, aquifer_code: str | None,
        current: dict[Parameter, float | None], lat: float, lon: float, row: pd.Series | None = None,
    ) -> tuple[dict[Parameter, ParameterForecast], dict]:
        now = datetime.now(INDIA_TIME)
        year = now.year + 1
        common = {
            "lat": lat, "lon": lon, "aquifer_pas_code": aquifer_code, "aquifer_mas_name": station.aquifer_mas_name,
            "state": station.state, "month": now.month, "is_post_monsoon": int(now.month >= 10),
            "latest_gwl_m": station.latest_gwl_m, "gwl_depletion_slope_m_per_yr": station.gwl_depletion_slope_m_per_yr,
        }
        if row is not None and self.v4:
            for gcol in self.v4.get("geophys_core_features", ()):
                common[gcol] = number(row.get(gcol))
        nearby_id = self.station_ids.get(station.station_key) if station.distance_km <= 15 else None
        result = {}
        exceedance = {}
        v4_bis_by_target = {
            entry["target"]: (key, entry)
            for key, entry in ((self.v4 or {}).get("bis_classifiers") or {}).items()
        }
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
            has_v4_clf = target in v4_bis_by_target and station.distance_km <= 25
            if history is not None and (has_forecast or has_v4_clf or (self.v3 and target in self.v3.classifiers)):
                features = common | history.lags(station_id, target, year)
                for field, lookup in self.covariate_lags.items():
                    features[f"lag1_{field}"] = lookup.get(station_id)
                if not v3_point or has_v4_clf:
                    features["idw5_other_stations"] = history.idw(point, station_id)
            v3_input = None
            can_show_v3_prob = (
                not has_v4_clf and self.v3 is not None and target in self.v3.classifiers and station.distance_km <= 25
                and (target != "iron" or (history_distance is not None and history_distance <= 15))
            )
            if has_v4_clf:
                evidence = "local_station" if station.distance_km <= 10 else "nearby_station"
                bkey, bentry = v4_bis_by_target[target]
                bvals = self._encode_feature_row(features, bentry["feature_names"], bentry["categories"])
                raw_p = float(bentry["model"].booster_.predict(bvals, num_threads=1)[0])
                cal_p = float(np.clip(bentry["calibrator"].predict_proba(np.array([[raw_p]]))[0, 1], 0.0, 1.0))
                exceedance[bkey] = ExceedanceProbability(
                    probability=round(cal_p, 4),
                    threshold_mg_l=float(bentry["threshold_mg_l"]),
                    label=bentry["label"],
                    evidence_mode=evidence,
                )
            if self.v3 is not None and (
                can_show_v3_prob or (has_forecast and (v3_point or target in self.v3.intervals))
            ):
                v3_input = self.v3.input(target, common, features, station_id)
            if can_show_v3_prob and self.v3 is not None:
                evidence = "local_station" if station.distance_km <= 10 else "nearby_station"
                key, value = self.v3.exceedance(target, v3_input, evidence)
                exceedance[key] = value
            if has_forecast:
                result[target] = self.predict(target, features, year, current[target], v3_input)
            else:
                result[target] = ParameterForecast(
                    forecast_method=method, forecast_note=note, forecast_year=year, unit=UNIT[target],
                    value=current[target] if method == "persistence_fallback" else None,
                    forecast_regime="persistence_fallback" if method == "persistence_fallback" else None,
                )
        return result, exceedance

    @staticmethod
    def _encode_feature_row(features: dict, feature_names: list[str], categories: dict) -> np.ndarray:
        values = []
        for feature in feature_names:
            value = features.get(feature)
            if feature in categories:
                allowed = categories[feature]
                value = allowed.index(value) if value in allowed else None
            values.append(np.nan if value is None else value)
        return np.array([values], dtype=np.float32)

    def predict(self, target: Parameter, features: dict, year: int, measured: float | None,
                v3_input: dict | None = None) -> ParameterForecast:
        uncertainty_method: Literal["split_cqr", "empirical_residual", "mondrian_conformal"] = "empirical_residual"
        note = "The interval uses empirical validation residuals."
        if self.v3 is not None and target in self.v3.point and v3_input is not None:
            estimate, regime, drivers = self.v3.estimate(target, v3_input)
            intervals = self.v3.point[target]["empirical_intervals"]
        elif self.v4 is not None and target in (self.v4.get("point_models") or {}):
            entry = self.v4["point_models"][target]
            intervals = entry["residual_quantiles"]
            estimate, drivers = self._v4_estimate(target, features, entry)
            regime = "geophysical_v4"
            uncertainty_method = entry.get("uncertainty_method", "empirical_residual")
            if uncertainty_method == "mondrian_conformal":
                note = "The interval uses regime-stratified (Mondrian) finite-sample conformal residuals."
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
        if self.v3 is not None and target in self.v3.intervals and v3_input is not None:
            low, high = self.v3.bounds(target, v3_input, float(value))
            note = "The interval uses quantile models adjusted on held-out calibration data."
            uncertainty_method = "split_cqr"
        return ParameterForecast(
            forecast_method="lightgbm_1yr", forecast_note=note, forecast_regime=regime,
            uncertainty_method=uncertainty_method, forecast_year=year, value=float(value),
            unit=UNIT[target], p10=float(low), p90=float(high), shap_drivers=drivers,
        )

    def _v4_estimate(self, target: Parameter, features: dict, entry: dict):
        feature_names = entry["feature_names"]
        row = self._encode_feature_row(features, feature_names, entry["categories"])
        booster = entry["model"].booster_
        drivers = []
        if target in {"hardness", "tds"}:
            contributions = booster.predict(row, pred_contrib=True, num_threads=1)[0]
            estimate = float(contributions.sum())
            top = np.argsort(-np.abs(contributions[:-1]), kind="stable")[:3]
            drivers = [
                ShapDriver(feature=feature_names[index], impact=float(contributions[index]),
                           direction="increases_estimate" if contributions[index] > 0 else "decreases_estimate")
                for index in top if contributions[index] != 0
            ]
        else:
            estimate = float(booster.predict(row, num_threads=1)[0])
        return estimate, drivers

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

    def mineral_history_context(
        self, row: pd.Series, station: StationProvenance,
    ) -> MineralHistoryContext | None:
        skey = datum(row.get("state_key")) or ""
        dkey = datum(row.get("district_key")) or ""
        dist_rows = self.mineral_trends_by_district.get((skey, dkey)) or []
        state_rows = self.mineral_trends_by_state.get(skey) or []
        dist_latest = dist_rows[-1]["year"] if dist_rows else 0
        state_latest = state_rows[-1]["year"] if state_rows else 0
        use_district = len(dist_rows) >= 5 and (state_latest - dist_latest) <= 4
        if use_district:
            points = [MineralHistoryPoint(**item) for item in dist_rows]
            return MineralHistoryContext(
                scope_label=f"{station.district}, {station.state}",
                match_level="district",
                years=[pt.year for pt in points],
                points=points,
            )
        if len(state_rows) >= 2:
            points = [MineralHistoryPoint(**item) for item in state_rows]
            return MineralHistoryContext(
                scope_label=station.state,
                match_level="state",
                years=[pt.year for pt in points],
                points=points,
            )
        if len(dist_rows) >= 2:
            points = [MineralHistoryPoint(**item) for item in dist_rows]
            return MineralHistoryContext(
                scope_label=f"{station.district}, {station.state}",
                match_level="district",
                years=[pt.year for pt in points],
                points=points,
            )
        return None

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
        forecasts, exceedance = self.forecasts(point, station, aquifer_code, current, lat, lon, row=row)
        future = current | {name: forecast.value for name, forecast in forecasts.items() if forecast.value is not None}
        hotspots = self.hotspot_context(point)
        screening = self.screening_risks(row)
        ingres_ctx = self.ingres_context(row)
        jjm_ctx = self.jjm_context(row)
        mineral_history = self.mineral_history_context(row, station)
        notes = [
            "Current conditions use historical monitoring samples. Individual parameters can come from different dates.",
            "BIS comparisons apply to tested parameters only. Confirm household chemistry and microbiology with a water test.",
            "The outlook carries the current estimate forward for readings without a forecast.",
        ]
        critical_hits = [h for h in hotspots if h.parameter in {"nitrate", "fluoride", "arsenic_ug_l", "uranium_ug_l", "lead"}]
        if critical_hits:
            labels = ", ".join(
                f"{h.parameter.replace('_ug_l', '')} (up to {h.max_value_within_25km:g} {h.unit}, {h.wells_within_25km} well{'s' if h.wells_within_25km != 1 else ''})"
                for h in critical_hits[:4]
            )
            notes.append(
                f"CGWB Pre-Monsoon 2024 verified exceedances within 25 km: {labels}. Test household supply before drinking."
            )
        return DomesticWaterImpactResponse(
            latitude=lat, longitude=lon, city=city, resolved_place=city, resolution_source="coordinate_input",
            nearest_station_km=distance, spatial_confidence=confidence, station=station, hydrogeology=hydro,
            coverage_mode={"low": "nearest_regional_fallback", "medium": "nearby_station", "high": "local_station"}[confidence],
            coverage_advisory=None,
            readings=readings, forecasts=forecasts, current_conditions=assess_use_cases(current),
            exceedance_probabilities=exceedance,
            future_outlook=assess_use_cases(future), recommended_treatment=recommended_treatment(current),
            nearby_surface_river=self.river_context(point),
            cgwb_2025_hotspots=hotspots,
            regional_screening_risks=screening,
            ingres_extraction_context=ingres_ctx,
            jjm_rural_supply_context=jjm_ctx,
            mineral_history=mineral_history,
            notes=notes,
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
