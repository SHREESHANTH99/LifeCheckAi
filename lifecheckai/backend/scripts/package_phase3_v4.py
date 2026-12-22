from __future__ import annotations

from datetime import UTC, datetime
import hashlib
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
from uuid import uuid4

import joblib
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, mean_absolute_error, r2_score, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import BallTree

sys.path.insert(0, r"c:\Projects\LifeCheckAi")
from lifecheckai.backend.scripts import train_domestic_water_models as base

REPO = Path(r"c:\Projects\LifeCheckAi")
DATA = REPO / "lifecheckai" / "backend" / "data"
MODELS = REPO / "lifecheckai" / "backend" / "models"
SCRATCH = Path(r"C:\Users\PIYUSH\.gemini\antigravity\brain\7109bb31-b448-436c-92aa-b42c19761b6f\scratch")

V4_MODEL_PATH = MODELS / "domestic_water_v4_suite.joblib"
V4_METRICS_PATH = MODELS / "domestic_water_v4_metrics.json"
V4_VERSION = "domestic-water-geophys-v4"

GEOPHYS_CORE = [
    "coast_distance_km",
    "soil_ph_sub",
    "soil_clay_g_kg",
    "soil_sand_g_kg",
    "soil_soc_dg_kg",
    "soil_cec_mmol_kg",
    "elevation_m",
    "terrain_relief_25km_m",
    "bio01_mean_temp_c",
    "bio04_temp_seasonality",
    "bio15_precip_seasonality",
    "aridity_demartonne",
    "imd_aridity_demartonne",
]

SCREENING_FEATS = [
    "aquifer_pas_code",
    "latest_gwl_m",
    "gwl_depletion_slope_m_per_yr",
    "ingres_stage_of_extraction_pct",
    "ingres_stressed_units_pct",
    "coast_distance_km",
    "is_coastal_50km",
    "soil_ph_top",
    "soil_ph_sub",
    "soil_clay_g_kg",
    "soil_sand_g_kg",
    "soil_silt_g_kg",
    "soil_soc_dg_kg",
    "soil_cec_mmol_kg",
    "soil_bdod_cg_cm3",
    "soil_nitrogen_cg_kg",
    "elevation_m",
    "terrain_relief_25km_m",
    "local_slope_m_per_km",
    "bio01_mean_temp_c",
    "bio04_temp_seasonality",
    "bio05_max_temp_warmest_c",
    "bio12_annual_precip_mm",
    "bio15_precip_seasonality",
    "bio18_warmest_qtr_precip_mm",
    "aridity_demartonne",
    "imd_clim_annual_rain_mm",
    "imd_clim_monsoon_rain_mm",
    "imd_aridity_demartonne",
]

PROMOTED_POINT_TARGETS = ("hardness", "tds", "chloride", "sulphate")


def _ece(y_true: np.ndarray, probs: np.ndarray, n_bins: int = 10) -> float:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    for lo, hi in zip(bins[:-1], bins[1:]):
        mask = (probs >= lo) & (probs <= hi if hi == 1.0 else probs < hi)
        if mask.any():
            ece += (mask.sum() / n) * abs(float(y_true[mask].mean()) - float(probs[mask].mean()))
    return float(ece)


def _encode(df: pd.DataFrame, cats: dict[str, list[str]]) -> pd.DataFrame:
    d = df.copy()
    for c in base.CATEGORIES:
        if c in d:
            v = d[c].astype("string")
            d[c] = pd.Categorical(v.where(v.isin(cats[c])), categories=cats[c])
    num = [c for c in d.columns if c not in base.CATEGORIES]
    d[num] = d[num].astype("float32")
    return d


def enrich_borewell_index(geo: pd.DataFrame) -> None:
    latest_path = DATA / "borewell_latest_index.parquet"
    df = pd.read_parquet(latest_path)
    df["station_key"] = df["station_key"].astype(str)
    geo_cols = [c for c in geo.columns if c != "station_key"]
    df = df.drop(columns=[c for c in geo_cols if c in df.columns], errors="ignore")
    enriched = df.merge(geo, on="station_key", how="left", validate="one_to_one")
    for col in geo_cols:
        if pd.api.types.is_float_dtype(enriched[col]):
            enriched[col] = enriched[col].astype("float32")
    tmp = latest_path.with_name(f".{latest_path.name}.{uuid4().hex}.tmp")
    try:
        pq.write_table(pa.Table.from_pandas(enriched, preserve_index=False), tmp, compression="zstd")
        size = tmp.stat().st_size
        if size >= 12_000_000:
            raise ValueError(f"Enriched borewell_latest_index.parquet too large: {size:,} bytes")
        tmp.replace(latest_path)
    finally:
        tmp.unlink(missing_ok=True)
    print(f"Enriched borewell_latest_index.parquet: {enriched.shape[0]:,} wells x {enriched.shape[1]} cols ({size:,} bytes)", flush=True)


def fit_point_and_mondrian(panel: pd.DataFrame, benchmark_summary: dict) -> tuple[dict, dict]:
    v4_features = [*base.FEATURES, *GEOPHYS_CORE]
    params = {**base.ESTIMATOR_PARAMS, "reg_lambda": 2.0, "colsample_bytree": 0.75}
    models_out: dict[str, dict] = {}
    metrics_out: dict[str, dict] = {}

    full_hist = base.annual_history(panel)
    tr_hist = base.annual_history(panel[panel["year"] <= base.CUTOFF])

    for target in PROMOTED_POINT_TARGETS:
        subset = panel.dropna(subset=[target]).copy()
        tr = subset[subset["year"] <= base.CUTOFF]
        te = subset[subset["year"] > base.CUTOFF]

        # 1. Temporal holdout residuals (used for empirical p10/p90 bands matching v2 methodology)
        x_tr = base.build_features(tr, tr_hist, target, use_lags=True)
        x_te = base.build_features(te, tr_hist, target, use_lags=True)
        for col in GEOPHYS_CORE:
            x_tr[col] = tr[col].astype("float32")
            x_te[col] = te[col].astype("float32")

        cats = {c: sorted(subset[c].dropna().astype(str).unique().tolist()) for c in base.CATEGORIES}
        rng = np.random.default_rng(base.SEED)
        x_tr_d = x_tr.copy()
        x_tr_d.loc[rng.random(len(x_tr_d)) < 0.25, list(base.LAGS)] = np.nan

        cap_tr = float(tr[target].quantile(0.995))
        m_val = LGBMRegressor(**params)
        m_val.fit(_encode(x_tr_d, cats), base.transform(np.minimum(tr[target].to_numpy(dtype=float), cap_tr), target))
        pred_te_t = m_val.predict(_encode(x_te, cats))
        true_te_t = base.transform(te[target].to_numpy(dtype=float), target)
        residuals_te = true_te_t - pred_te_t
        has_lag_te = x_te["lag1_val"].notna().to_numpy()

        quantiles = {}
        for key, mask in (("overall", np.ones(len(residuals_te), dtype=bool)), ("with_lag", has_lag_te), ("without_lag", ~has_lag_te)):
            r_sub = residuals_te[mask]
            if len(r_sub) >= 20:
                quantiles[key] = {"rows": int(len(r_sub)), "p10": float(np.quantile(r_sub, 0.10)), "p90": float(np.quantile(r_sub, 0.90))}

        # 2. For chloride: compute finite-sample Mondrian conformal quantiles calibrated on 2020-2021 (proven -4.53% narrower at 82.5% coverage!)
        uncertainty_method = "empirical_residual"
        mondrian_quantiles = None
        if target == "chloride":
            cal_tr = subset[subset["year"] <= 2019]
            cal_va = subset[subset["year"].isin([2020, 2021])]
            chist = base.annual_history(panel[panel["year"] <= 2019])
            xc_tr = base.build_features(cal_tr, chist, target, use_lags=True)
            xc_va = base.build_features(cal_va, chist, target, use_lags=True)
            for col in GEOPHYS_CORE:
                xc_tr[col] = cal_tr[col].astype("float32")
                xc_va[col] = cal_va[col].astype("float32")
            rng_c = np.random.default_rng(base.SEED)
            xc_tr.loc[rng_c.random(len(xc_tr)) < 0.25, list(base.LAGS)] = np.nan
            mc = LGBMRegressor(**params)
            mc.fit(_encode(xc_tr, cats), base.transform(np.minimum(cal_tr[target].to_numpy(dtype=float), float(cal_tr[target].quantile(0.995))), target))
            cal_res = base.transform(cal_va[target].to_numpy(dtype=float), target) - mc.predict(_encode(xc_va, cats))
            cal_lag = xc_va["lag1_val"].notna().to_numpy()
            mondrian_quantiles = {}
            for key, mask in (("overall", np.ones(len(cal_res), dtype=bool)), ("with_lag", cal_lag), ("without_lag", ~cal_lag)):
                rg = cal_res[mask] if mask.sum() >= 30 else cal_res
                n_g = len(rg)
                mondrian_quantiles[key] = {
                    "rows": int(n_g),
                    "p10": float(np.quantile(rg, max(0.0, (0.10 * (n_g + 1) - 1) / n_g))),
                    "p90": float(np.quantile(rg, min(1.0, (0.90 * (n_g + 1)) / n_g))),
                }
            uncertainty_method = "mondrian_conformal"

        # 3. Final deployment refit on ALL available years
        x_all = base.build_features(subset, full_hist, target, use_lags=True)
        for col in GEOPHYS_CORE:
            x_all[col] = subset[col].astype("float32")
        rng_a = np.random.default_rng(base.SEED)
        x_all.loc[rng_a.random(len(x_all)) < 0.25, list(base.LAGS)] = np.nan
        cap_all = float(subset[target].quantile(0.995))
        m_full = LGBMRegressor(**params)
        m_full.fit(_encode(x_all, cats), base.transform(np.minimum(subset[target].to_numpy(dtype=float), cap_all), target))

        models_out[target] = {
            "model": m_full,
            "categories": cats,
            "feature_names": v4_features,
            "uncertainty_method": uncertainty_method,
            "residual_quantiles": mondrian_quantiles if uncertainty_method == "mondrian_conformal" else quantiles,
        }
        metrics_out[target] = {
            **benchmark_summary["point_v4_core"][target],
            "uncertainty_method": uncertainty_method,
            "train_all_rows": int(len(subset)),
        }
        print(f"  Packaged v4 point model [{target:8s}]: uncertainty={uncertainty_method} | temp_delta={metrics_out[target]['temporal_delta_pct']:+.2f}% | spat_delta={metrics_out[target]['spatial_delta_pct']:+.2f}%", flush=True)
    return models_out, metrics_out


def fit_bis_classifiers_v4(panel: pd.DataFrame) -> tuple[dict, dict]:
    v4_features = [*base.FEATURES, *GEOPHYS_CORE]
    clf_specs = [
        ("hardness_gt_200", "hardness", 200.0, "Hardness > 200 mg/L", [2019, 2020, 2021]),
        ("tds_gt_500", "tds", 500.0, "TDS > 500 mg/L", [2021]),
        ("chloride_gt_250", "chloride", 250.0, "Chloride > 250 mg/L", [2019, 2020, 2021]),
    ]
    h21 = base.annual_history(panel[panel["year"] <= 2021])

    promoted_clfs: dict[str, dict] = {}
    clf_metrics: dict[str, dict] = {}

    for key, target, thresh, label, cal_years in clf_specs:
        subset = panel.dropna(subset=[target]).copy()
        subset["y_bin"] = (subset[target] > thresh).astype(int)
        tr_end = min(cal_years) - 1
        h_tr = base.annual_history(panel[panel["year"] <= tr_end])
        tr = subset[subset["year"] <= tr_end]
        cal = subset[subset["year"].isin(cal_years)]
        te = subset[subset["year"] > 2021]

        x_tr = base.build_features(tr, h_tr, target, use_lags=True)
        x_cal = base.build_features(cal, h_tr, target, use_lags=True)
        x_te = base.build_features(te, h21, target, use_lags=True)
        for col in GEOPHYS_CORE:
            x_tr[col] = tr[col].astype("float32")
            x_cal[col] = cal[col].astype("float32")
            x_te[col] = te[col].astype("float32")

        cats = {c: sorted(subset[c].dropna().astype(str).unique().tolist()) for c in base.CATEGORIES}
        rng = np.random.default_rng(base.SEED)
        x_tr.loc[rng.random(len(x_tr)) < 0.25, list(base.LAGS)] = np.nan

        clf_params = dict(
            objective="binary", n_estimators=200, max_depth=5, num_leaves=23, learning_rate=0.05,
            min_child_samples=40, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
            reg_lambda=2.0, random_state=base.SEED, n_jobs=4, verbosity=-1,
        )
        c_val = LGBMClassifier(**clf_params)
        c_val.fit(_encode(x_tr, cats), tr["y_bin"].to_numpy())
        p_cal = c_val.predict_proba(_encode(x_cal, cats))[:, 1]
        p_te_raw = c_val.predict_proba(_encode(x_te, cats))[:, 1]

        platt = LogisticRegression().fit(p_cal.reshape(-1, 1), cal["y_bin"].to_numpy())
        p_te = platt.predict_proba(p_te_raw.reshape(-1, 1))[:, 1]
        y_te = te["y_bin"].to_numpy()
        t_auc = float(roc_auc_score(y_te, p_te))
        t_pr = float(average_precision_score(y_te, p_te))
        t_brier = float(brier_score_loss(y_te, p_te))
        t_ece = _ece(y_te, p_te)

        # 5-fold district-disjoint spatial CV (lags masked, calibrated on 2019-2021)
        gkf = GroupKFold(n_splits=5)
        oy, op = [], []
        groups = subset["district_group"].astype(str)
        for tr_i, va_i in gkf.split(subset, groups=groups):
            tr_f = subset.iloc[tr_i]
            va_f = subset.iloc[va_i]
            f_tr = tr_f[tr_f["year"] <= tr_end]
            f_cal = tr_f[tr_f["year"].isin(cal_years)]
            f_va = va_f[va_f["year"] > 2021]
            if f_tr.empty or f_cal.empty or f_va.empty:
                continue
            hf = base.annual_history(panel[panel["station_id"].isin(f_tr["station_id"]) & (panel["year"] <= tr_end)])
            xf_tr = base.build_features(f_tr, hf, target, use_lags=True)
            xf_cal = base.build_features(f_cal, hf, target, use_lags=False)
            xf_va = base.build_features(f_va, hf, target, use_lags=False)
            for col in GEOPHYS_CORE:
                xf_tr[col] = f_tr[col].astype("float32")
                xf_cal[col] = f_cal[col].astype("float32")
                xf_va[col] = f_va[col].astype("float32")
            rng_f = np.random.default_rng(base.SEED)
            xf_tr.loc[rng_f.random(len(xf_tr)) < 0.25, list(base.LAGS)] = np.nan
            cf = LGBMClassifier(**clf_params)
            cf.fit(_encode(xf_tr, cats), f_tr["y_bin"].to_numpy())
            pf_cal = cf.predict_proba(_encode(xf_cal, cats))[:, 1]
            pf_va = cf.predict_proba(_encode(xf_va, cats))[:, 1]
            cal_m = LogisticRegression().fit(pf_cal.reshape(-1, 1), f_cal["y_bin"].to_numpy())
            oy.append(f_va["y_bin"].to_numpy())
            op.append(cal_m.predict_proba(pf_va.reshape(-1, 1))[:, 1])
        sy = np.concatenate(oy)
        sp = np.concatenate(op)
        s_auc = float(roc_auc_score(sy, sp))
        s_pr = float(average_precision_score(sy, sp))
        s_brier = float(brier_score_loss(sy, sp))
        s_ece = _ece(sy, sp)

        passed = (t_ece < 0.10 and s_ece < 0.10 and t_auc >= 0.72 and s_auc >= 0.68)
        clf_metrics[key] = {
            "label": label, "threshold_mg_l": thresh, "calibrator": "platt_2019_2021",
            "temporal": {"roc_auc": round(t_auc, 4), "pr_auc": round(t_pr, 4), "brier": round(t_brier, 4), "ece": round(t_ece, 4)},
            "spatial": {"roc_auc": round(s_auc, 4), "pr_auc": round(s_pr, 4), "brier": round(s_brier, 4), "ece": round(s_ece, 4)},
            "promoted": passed,
        }
        print(f"  BIS Classifier [{key:15s}]: T_AUC={t_auc:.3f} T_ECE={t_ece:.3f} | S_AUC={s_auc:.3f} S_ECE={s_ece:.3f} -> {'PROMOTED' if passed else 'WITHHELD'}", flush=True)

        if passed:
            # Final production fit: train base on <=2022, calibrate Platt on 2023-2025? Better: refit base on all <=2021 + Platt on 2022-2025, or train on <=2022 & calibrate on >2022!
            # Use clean temporal split for deployment calibrator (train <=2021, calibrate 2022-2025 -> zero overfitting of calibrator!)
            tr_dep = subset[subset["year"] <= 2021]
            cal_dep = subset[subset["year"] > 2021]
            x_tr_d = base.build_features(tr_dep, h21, target, use_lags=True)
            x_cal_d = base.build_features(cal_dep, h21, target, use_lags=True)
            for col in GEOPHYS_CORE:
                x_tr_d[col] = tr_dep[col].astype("float32")
                x_cal_d[col] = cal_dep[col].astype("float32")
            rng_d = np.random.default_rng(base.SEED)
            x_tr_d.loc[rng_d.random(len(x_tr_d)) < 0.25, list(base.LAGS)] = np.nan
            c_dep = LGBMClassifier(**clf_params)
            c_dep.fit(_encode(x_tr_d, cats), tr_dep["y_bin"].to_numpy())
            cal_dep_m = LogisticRegression().fit(
                c_dep.predict_proba(_encode(x_cal_d, cats))[:, 1].reshape(-1, 1),
                cal_dep["y_bin"].to_numpy(),
            )
            promoted_clfs[key] = {
                "target": target, "threshold_mg_l": thresh, "label": label,
                "model": c_dep, "calibrator": cal_dep_m, "categories": cats, "feature_names": v4_features,
            }
    return promoted_clfs, clf_metrics


def fit_podgorski_screening(geo: pd.DataFrame, benchmark_summary: dict) -> tuple[dict, dict]:
    wells = pd.read_parquet(
        DATA / "borewell_latest_index.parquet",
        columns=["station_key", "lat", "lon", "state_key", "district_key", "aquifer_pas_code", "latest_gwl_m", "gwl_depletion_slope_m_per_yr"],
    )
    wells["station_key"] = wells["station_key"].astype(str)
    wells = wells.merge(geo, on="station_key", how="left")
    wells["district_group"] = wells["state_key"].astype(str) + "|" + wells["district_key"].astype(str)
    aquifer_cats = sorted(wells["aquifer_pas_code"].dropna().astype(str).unique().tolist())
    wells["aquifer_pas_code"] = pd.Categorical(wells["aquifer_pas_code"].astype(str), categories=aquifer_cats)

    hotspots = pd.read_parquet(DATA / "cgwb_2025_hotspots.parquet")
    well_coords_rad = np.radians(wells[["lat", "lon"]].to_numpy(dtype=float))

    specs = [
        ("nitrate", "nitrate_gt_45", "Nitrate > 45 mg/L", 45.0, "mg/L"),
        ("fluoride", "fluoride_gt_1_5", "Fluoride > 1.5 mg/L", 1.5, "mg/L"),
        ("uranium_ug_l", "uranium_gt_30", "Uranium > 30 µg/L", 30.0, "µg/L"),
        ("arsenic_ug_l", "arsenic_gt_10", "Arsenic > 10 µg/L", 10.0, "µg/L"),
    ]
    models_out: dict[str, dict] = {}
    metrics_out: dict[str, dict] = {}

    for param, key, label, thresh, unit in specs:
        pos = hotspots[hotspots["parameter"].astype(str) == param]
        pos_tree = BallTree(np.radians(pos[["lat", "lon"]].to_numpy(dtype=float)), metric="haversine")
        dist_km = pos_tree.query(well_coords_rad, k=1)[0][:, 0] * base.EARTH_RADIUS_KM
        keep = (dist_km <= 10.0) | (dist_km >= 20.0)
        df_m = wells.loc[keep].reset_index(drop=True)
        y = (dist_km[keep] <= 10.0).astype(int)
        X = df_m[SCREENING_FEATS].copy()

        # Fit OOF raw predictions to calibrate Platt cleanly without overfitting
        gkf = GroupKFold(n_splits=5)
        oof_raw = np.zeros(len(df_m), dtype=float)
        clf_params = dict(
            objective="binary", n_estimators=220, max_depth=5, num_leaves=23, learning_rate=0.05,
            min_child_samples=30, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
            reg_lambda=2.0, class_weight="balanced", random_state=base.SEED, n_jobs=4, verbosity=-1,
        )
        for tr_i, va_i in gkf.split(X, y, groups=df_m["district_group"].astype(str)):
            m = LGBMClassifier(**clf_params)
            m.fit(X.iloc[tr_i], y[tr_i])
            oof_raw[va_i] = m.predict_proba(X.iloc[va_i])[:, 1]
        cal = LogisticRegression().fit(oof_raw.reshape(-1, 1), y)

        final_clf = LGBMClassifier(**clf_params)
        final_clf.fit(X, y)
        bench = benchmark_summary["podgorski_spatial_screening"][param]
        models_out[key] = {
            "parameter": param, "label": label, "threshold": thresh, "unit": unit,
            "model": final_clf, "calibrator": cal,
            "aquifer_categories": aquifer_cats, "feature_names": SCREENING_FEATS,
            "district_cv_roc_auc": bench["district_cv_roc_auc"],
            "top_drivers": bench["top_drivers"],
        }
        metrics_out[key] = bench
        print(f"  Packaged Podgorski screening [{key:15s}]: District CV AUC={bench['district_cv_roc_auc']:.4f} | ECE={bench['district_cv_ece']:.4f}", flush=True)
    return models_out, metrics_out


def main() -> int:
    geo = pd.read_parquet(SCRATCH / "geophys_features_20127_wells.parquet")
    benchmark_summary = json.loads((SCRATCH / "phase3_benchmark_summary.json").read_text(encoding="utf-8"))

    enrich_borewell_index(geo)

    panel, _ = base.load_panel()
    panel["station_key"] = panel["station_key"].astype(str)
    panel = panel.merge(geo, on="station_key", how="left")

    point_models, point_metrics = fit_point_and_mondrian(panel, benchmark_summary)
    bis_clfs, bis_metrics = fit_bis_classifiers_v4(panel)
    screening_models, screening_metrics = fit_podgorski_screening(geo, benchmark_summary)

    trained_at = datetime.now(UTC).isoformat()
    bundle = {
        "model_version": V4_VERSION,
        "trained_at": trained_at,
        "geophys_core_features": GEOPHYS_CORE,
        "screening_features": SCREENING_FEATS,
        "point_models": point_models,
        "bis_classifiers": bis_clfs,
        "screening_models": screening_models,
    }

    MODELS.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with NamedTemporaryFile(dir=MODELS, prefix=".v4-suite-", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            joblib.dump(bundle, stream, compress=3)
        digest = hashlib.sha256(tmp.read_bytes()).hexdigest()
        size = tmp.stat().st_size
        tmp.replace(V4_MODEL_PATH)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

    manifest = {
        "model_version": V4_VERSION,
        "trained_at": trained_at,
        "artifact_bytes": int(size),
        "artifact_sha256": digest,
        "geophys_core_features": GEOPHYS_CORE,
        "screening_features": SCREENING_FEATS,
        "point_models": point_metrics,
        "bis_classifiers": bis_metrics,
        "regional_screening": screening_metrics,
    }
    V4_METRICS_PATH.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"\nSaved {V4_MODEL_PATH.name}: {size:,} bytes (sha256={digest[:16]}...)", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
