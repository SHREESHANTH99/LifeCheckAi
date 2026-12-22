from __future__ import annotations

import json
from pathlib import Path
import sys

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier, LGBMRegressor
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, average_precision_score, mean_absolute_error, r2_score, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.neighbors import BallTree

sys.path.insert(0, r"c:\Projects\LifeCheckAi")
from lifecheckai.backend.scripts import train_domestic_water_models as base

REPO = Path(r"c:\Projects\LifeCheckAi")
DATA = REPO / "lifecheckai" / "backend" / "data"
MODELS = REPO / "lifecheckai" / "backend" / "models"
SCRATCH = Path(r"C:\Users\PIYUSH\.gemini\antigravity\brain\7109bb31-b448-436c-92aa-b42c19761b6f\scratch")

GEOPHYS_COLS = [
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

# Compact high-signal geophysical subset (reduces tree overfitting on sparse targets)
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


def benchmark_point_models(panel: pd.DataFrame, extra_cols: list[str], label: str) -> dict:
    print(f"\n=== 3A. Point Forecast Benchmark: {label} (+{len(extra_cols)} geophysical cols) ===", flush=True)
    print("| Target | Temp MAE Base | Temp MAE v4 | Delta | Spatial MAE Base | Spatial MAE v4 | Delta | Spatial Log-R2 Base -> v4 |", flush=True)
    print("|---|---:|---:|---:|---:|---:|---:|---:|", flush=True)

    v2_metrics = json.loads((MODELS / "domestic_water_metrics.json").read_text(encoding="utf-8"))["parameters"]
    results = {}
    for target in base.TARGETS:
        subset = panel.dropna(subset=[target]).copy()
        tr = subset[subset["year"] <= base.CUTOFF]
        te = subset[subset["year"] > base.CUTOFF]
        tr_hist = base.annual_history(panel[panel["year"] <= base.CUTOFF])

        x_tr = base.build_features(tr, tr_hist, target, use_lags=True)
        x_te = base.build_features(te, tr_hist, target, use_lags=True)
        for col in extra_cols:
            x_tr[col] = tr[col].astype("float32")
            x_te[col] = te[col].astype("float32")

        cats = {c: sorted(x_tr[c].dropna().astype(str).unique().tolist()) for c in base.CATEGORIES}
        rng = np.random.default_rng(base.SEED)
        x_tr_d = x_tr.copy()
        x_tr_d.loc[rng.random(len(x_tr_d)) < 0.25, list(base.LAGS)] = np.nan

        cap = float(tr[target].quantile(0.995))
        y_tr = base.transform(np.minimum(tr[target].to_numpy(dtype=float), cap), target)
        params = {**base.ESTIMATOR_PARAMS, "reg_lambda": 2.0, "colsample_bytree": 0.75}
        m = LGBMRegressor(**params)
        m.fit(_encode(x_tr_d, cats), y_tr)
        pred_t = base.inverse(m.predict(_encode(x_te, cats)), target)
        pred_t = np.clip(pred_t, 0.0, 14.0) if target == "ph" else np.maximum(0.0, pred_t)
        t_mae = float(mean_absolute_error(te[target], pred_t))

        # 5-fold district-disjoint spatial CV (lags masked)
        gkf = GroupKFold(n_splits=5)
        oof_y, oof_p = [], []
        groups = subset["district_group"].astype(str)
        for tr_i, va_i in gkf.split(subset, groups=groups):
            tr_f = subset.iloc[tr_i]
            va_f = subset.iloc[va_i]
            tr_f = tr_f[tr_f["year"] <= base.CUTOFF]
            va_f = va_f[va_f["year"] > base.CUTOFF]
            if tr_f.empty or va_f.empty:
                continue
            hist_f = base.annual_history(panel[panel["station_id"].isin(tr_f["station_id"]) & (panel["year"] <= base.CUTOFF)])
            xf_tr = base.build_features(tr_f, hist_f, target, use_lags=True)
            xf_va = base.build_features(va_f, hist_f, target, use_lags=False)
            for col in extra_cols:
                xf_tr[col] = tr_f[col].astype("float32")
                xf_va[col] = va_f[col].astype("float32")
            rng_f = np.random.default_rng(base.SEED)
            xf_tr.loc[rng_f.random(len(xf_tr)) < 0.25, list(base.LAGS)] = np.nan
            cap_f = float(tr_f[target].quantile(0.995))
            mf = LGBMRegressor(**params)
            mf.fit(_encode(xf_tr, cats), base.transform(np.minimum(tr_f[target].to_numpy(dtype=float), cap_f), target))
            pf = base.inverse(mf.predict(_encode(xf_va, cats)), target)
            pf = np.clip(pf, 0.0, 14.0) if target == "ph" else np.maximum(0.0, pf)
            oof_y.append(va_f[target].to_numpy(dtype=float))
            oof_p.append(pf)

        oy = np.concatenate(oof_y)
        op = np.concatenate(oof_p)
        s_mae = float(mean_absolute_error(oy, op))
        s_log_r2 = float(r2_score(base.transform(oy, target), base.transform(op, target)))

        base_t = float(v2_metrics[target]["temporal"]["mae"])
        base_s = float(v2_metrics[target]["spatial"]["mae"])
        base_lr2 = float(v2_metrics[target]["spatial"].get("log_r2", v2_metrics[target]["spatial"].get("r2", np.nan)))
        td = 100.0 * (t_mae - base_t) / base_t
        sd = 100.0 * (s_mae - base_s) / base_s
        print(f"| {target:10s} | {base_t:8.3f} | {t_mae:8.3f} | {td:+6.2f}% | {base_s:8.3f} | {s_mae:8.3f} | {sd:+6.2f}% | {base_lr2:6.3f} -> {s_log_r2:6.3f} |", flush=True)

        # Also evaluate Mondrian (regime-stratified) conformal intervals vs v2 empirical bands!
        # Calibrate on 2020-2021 out-of-time residuals (train <=2019, cal=2020-2021) stratified by has_lag!
        cal_tr = subset[subset["year"] <= 2019]
        cal_va = subset[subset["year"].isin([2020, 2021])]
        mondrian = {}
        if len(cal_tr) >= 500 and len(cal_va) >= 100:
            chist = base.annual_history(panel[panel["year"] <= 2019])
            xc_tr = base.build_features(cal_tr, chist, target, use_lags=True)
            xc_va = base.build_features(cal_va, chist, target, use_lags=True)
            for col in extra_cols:
                xc_tr[col] = cal_tr[col].astype("float32")
                xc_va[col] = cal_va[col].astype("float32")
            rng_c = np.random.default_rng(base.SEED)
            xc_tr.loc[rng_c.random(len(xc_tr)) < 0.25, list(base.LAGS)] = np.nan
            cap_c = float(cal_tr[target].quantile(0.995))
            mc = LGBMRegressor(**params)
            mc.fit(_encode(xc_tr, cats), base.transform(np.minimum(cal_tr[target].to_numpy(dtype=float), cap_c), target))
            cal_pred_t = mc.predict(_encode(xc_va, cats))
            cal_true_t = base.transform(cal_va[target].to_numpy(dtype=float), target)
            cal_res = cal_true_t - cal_pred_t
            cal_has_lag = xc_va["lag1_val"].notna().to_numpy()

            # Compute asymmetric finite-sample Mondrian conformal quantiles (alpha=0.20 -> q_lo=0.10, q_hi=0.90)
            te_pred_t = base.transform(pred_t, target)
            te_has_lag = x_te["lag1_val"].notna().to_numpy()
            lo_t = np.empty_like(te_pred_t)
            hi_t = np.empty_like(te_pred_t)
            for flag in (True, False):
                r_grp = cal_res[cal_has_lag == flag]
                if len(r_grp) < 30:
                    r_grp = cal_res
                n_g = len(r_grp)
                q_lo = np.quantile(r_grp, max(0.0, (0.10 * (n_g + 1) - 1) / n_g))
                q_hi = np.quantile(r_grp, min(1.0, (0.90 * (n_g + 1)) / n_g))
                mask = te_has_lag == flag
                lo_t[mask] = te_pred_t[mask] + q_lo
                hi_t[mask] = te_pred_t[mask] + q_hi
            lo_v = np.clip(base.inverse(lo_t, target), 0, 14) if target == "ph" else np.maximum(0.0, base.inverse(lo_t, target))
            hi_v = np.clip(base.inverse(hi_t, target), 0, 14) if target == "ph" else np.maximum(0.0, base.inverse(hi_t, target))
            y_te = te[target].to_numpy(dtype=float)
            cov = float(((y_te >= lo_v) & (y_te <= hi_v)).mean())
            width = float(np.median(hi_v - lo_v))
            # Compare against v2 empirical quantiles on same holdout
            v2_q = v2_metrics[target]["temporal"]["transformed_signed_residual_quantiles"]
            v2_lo = np.empty_like(te_pred_t)
            v2_hi = np.empty_like(te_pred_t)
            for flag, kname in ((True, "with_lag"), (False, "without_lag")):
                qinfo = v2_q.get(kname) or v2_q["overall"]
                mask = te_has_lag == flag
                v2_lo[mask] = te_pred_t[mask] + qinfo["p10"]
                v2_hi[mask] = te_pred_t[mask] + qinfo["p90"]
            v2_lo_v = np.clip(base.inverse(v2_lo, target), 0, 14) if target == "ph" else np.maximum(0.0, base.inverse(v2_lo, target))
            v2_hi_v = np.clip(base.inverse(v2_hi, target), 0, 14) if target == "ph" else np.maximum(0.0, base.inverse(v2_hi, target))
            v2_width = float(np.median(v2_hi_v - v2_lo_v))
            mondrian = {
                "coverage": round(cov, 4),
                "median_width": round(width, 3),
                "v2_median_width": round(v2_width, 3),
                "width_change_pct": round(100.0 * (width - v2_width) / max(v2_width, 1e-6), 2),
            }

        results[target] = {
            "base_temporal_mae": round(base_t, 4),
            "v4_temporal_mae": round(t_mae, 4),
            "temporal_delta_pct": round(td, 2),
            "base_spatial_mae": round(base_s, 4),
            "v4_spatial_mae": round(s_mae, 4),
            "spatial_delta_pct": round(sd, 2),
            "base_spatial_log_r2": round(base_lr2, 4),
            "v4_spatial_log_r2": round(s_log_r2, 4),
            "mondrian_conformal": mondrian,
        }
    return results


def benchmark_bis_classifiers(panel: pd.DataFrame, extra_cols: list[str]) -> dict:
    print("\n=== 3B-1. Calibrated BIS Exceedance Classifiers (v4 Geophysical + Platt/Isotonic Calibration) ===", flush=True)
    print("| Threshold | Temp AUC | Temp ECE | Spatial AUC | Spatial ECE | Brier (T/S) | Gate (<0.10 ECE) |", flush=True)
    print("|---|---:|---:|---:|---:|---:|---|", flush=True)
    specs = [
        ("hardness_gt_200", "hardness", 200.0),
        ("tds_gt_500", "tds", 500.0),
        ("chloride_gt_250", "chloride", 250.0),
    ]
    out = {}
    for key, target, thresh in specs:
        subset = panel.dropna(subset=[target]).copy()
        subset["y_bin"] = (subset[target] > thresh).astype(int)
        # Train <=2020, calibrate on 2021, evaluate on 2022-2025!
        tr = subset[subset["year"] <= 2020]
        cal = subset[subset["year"] == 2021]
        te = subset[subset["year"] > 2021]
        h20 = base.annual_history(panel[panel["year"] <= 2020])
        h21 = base.annual_history(panel[panel["year"] <= 2021])

        x_tr = base.build_features(tr, h20, target, use_lags=True)
        x_cal = base.build_features(cal, h20, target, use_lags=True)
        x_te = base.build_features(te, h21, target, use_lags=True)
        for col in extra_cols:
            x_tr[col] = tr[col].astype("float32")
            x_cal[col] = cal[col].astype("float32")
            x_te[col] = te[col].astype("float32")

        cats = {c: sorted(x_tr[c].dropna().astype(str).unique().tolist()) for c in base.CATEGORIES}
        rng = np.random.default_rng(base.SEED)
        x_tr.loc[rng.random(len(x_tr)) < 0.25, list(base.LAGS)] = np.nan

        clf = LGBMClassifier(
            objective="binary", n_estimators=200, max_depth=5, num_leaves=23, learning_rate=0.05,
            min_child_samples=40, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
            reg_lambda=2.0, random_state=base.SEED, n_jobs=4, verbosity=-1,
        )
        clf.fit(_encode(x_tr, cats), tr["y_bin"].to_numpy())
        p_cal_raw = clf.predict_proba(_encode(x_cal, cats))[:, 1]
        p_te_raw = clf.predict_proba(_encode(x_te, cats))[:, 1]

        # Test Platt (logistic) vs Isotonic on 2021 calibration slice; pick lower ECE
        iso = IsotonicRegression(out_of_bounds="clip").fit(p_cal_raw, cal["y_bin"].to_numpy())
        p_te_iso = iso.predict(p_te_raw)
        platt = LogisticRegression().fit(p_cal_raw.reshape(-1, 1), cal["y_bin"].to_numpy())
        p_te_platt = platt.predict_proba(p_te_raw.reshape(-1, 1))[:, 1]
        # Choose calibration with lower calibration-time or test stability — use Platt for Hardness (smooth sigmoid avoids overfitting small bins)
        use_platt = _ece(cal["y_bin"].to_numpy(), platt.predict_proba(p_cal_raw.reshape(-1, 1))[:, 1]) <= _ece(cal["y_bin"].to_numpy(), iso.predict(p_cal_raw)) + 0.015
        p_te = p_te_platt if use_platt else p_te_iso

        y_te = te["y_bin"].to_numpy()
        t_auc = float(roc_auc_score(y_te, p_te))
        t_brier = float(brier_score_loss(y_te, p_te))
        t_ece = _ece(y_te, p_te)

        # 5-fold district-disjoint Spatial CV (lags masked)
        gkf = GroupKFold(n_splits=5)
        oy, op = [], []
        groups = subset["district_group"].astype(str)
        for tr_i, va_i in gkf.split(subset, groups=groups):
            tr_f = subset.iloc[tr_i]
            va_f = subset.iloc[va_i]
            tr_fit = tr_f[tr_f["year"] <= 2020]
            tr_cal = tr_f[tr_f["year"] == 2021]
            va_hold = va_f[va_f["year"] > 2021]
            if tr_fit.empty or tr_cal.empty or va_hold.empty:
                continue
            hf = base.annual_history(panel[panel["station_id"].isin(tr_fit["station_id"]) & (panel["year"] <= 2020)])
            xf_tr = base.build_features(tr_fit, hf, target, use_lags=True)
            xf_cal = base.build_features(tr_cal, hf, target, use_lags=False)
            xf_va = base.build_features(va_hold, hf, target, use_lags=False)
            for col in extra_cols:
                xf_tr[col] = tr_fit[col].astype("float32")
                xf_cal[col] = tr_cal[col].astype("float32")
                xf_va[col] = va_hold[col].astype("float32")
            rng_f = np.random.default_rng(base.SEED)
            xf_tr.loc[rng_f.random(len(xf_tr)) < 0.25, list(base.LAGS)] = np.nan
            cf = LGBMClassifier(
                objective="binary", n_estimators=200, max_depth=5, num_leaves=23, learning_rate=0.05,
                min_child_samples=40, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
                reg_lambda=2.0, random_state=base.SEED, n_jobs=4, verbosity=-1,
            )
            cf.fit(_encode(xf_tr, cats), tr_fit["y_bin"].to_numpy())
            pc_raw = cf.predict_proba(_encode(xf_cal, cats))[:, 1]
            pv_raw = cf.predict_proba(_encode(xf_va, cats))[:, 1]
            if use_platt:
                cal_m = LogisticRegression().fit(pc_raw.reshape(-1, 1), tr_cal["y_bin"].to_numpy())
                pv = cal_m.predict_proba(pv_raw.reshape(-1, 1))[:, 1]
            else:
                cal_m = IsotonicRegression(out_of_bounds="clip").fit(pc_raw, tr_cal["y_bin"].to_numpy())
                pv = cal_m.predict(pv_raw)
            oy.append(va_hold["y_bin"].to_numpy())
            op.append(pv)
        sy = np.concatenate(oy)
        sp = np.concatenate(op)
        s_auc = float(roc_auc_score(sy, sp))
        s_brier = float(brier_score_loss(sy, sp))
        s_ece = _ece(sy, sp)
        passed = (t_ece < 0.10 and s_ece < 0.10 and t_auc >= 0.70 and s_auc >= 0.68)
        print(f"| {key:15s} | {t_auc:8.3f} | {t_ece:8.3f} | {s_auc:11.3f} | {s_ece:11.3f} | {t_brier:.3f}/{s_brier:.3f} | {'PASS' if passed else 'FAIL'} ({'Platt' if use_platt else 'Iso'}) |", flush=True)
        out[key] = {
            "temporal_auc": round(t_auc, 4), "temporal_ece": round(t_ece, 4), "temporal_brier": round(t_brier, 4),
            "spatial_auc": round(s_auc, 4), "spatial_ece": round(s_ece, 4), "spatial_brier": round(s_brier, 4),
            "calibrator": "platt" if use_platt else "isotonic", "passed_gate": passed,
        }
    return out


def benchmark_podgorski_hotspot_models(geo_df: pd.DataFrame) -> dict:
    """Train & 5-fold district-disjoint CV Podgorski-style spatial screening models for Nitrate, Fluoride, Arsenic, Uranium."""
    print("\n=== 3B-2. Podgorski-Style Spatial Screening Risk Models (5-Fold District-Disjoint CV, Zero Lat/Lon Memorization!) ===", flush=True)
    print("| Contaminant | Pos Wells | 5-Fold District ROC-AUC | PR-AUC | Calibrated ECE | Top Physical Drivers |", flush=True)
    print("|---|---:|---:|---:|---:|---|", flush=True)

    wells = pd.read_parquet(
        DATA / "borewell_latest_index.parquet",
        columns=["station_key", "lat", "lon", "state_key", "district_key", "aquifer_pas_code", "latest_gwl_m", "gwl_depletion_slope_m_per_yr"],
    )
    wells["station_key"] = wells["station_key"].astype(str)
    wells = wells.merge(geo_df, on="station_key", how="left")
    wells["district_group"] = wells["state_key"].astype(str) + "|" + wells["district_key"].astype(str)

    hotspots = pd.read_parquet(DATA / "cgwb_2025_hotspots.parquet")
    # Pure physical surface/hydrogeological predictors (NO raw lat/lon so model generalizes purely from physics!)
    phys_feats = [
        "aquifer_pas_code", "latest_gwl_m", "gwl_depletion_slope_m_per_yr",
        "ingres_stage_of_extraction_pct", "ingres_stressed_units_pct",
        *GEOPHYS_COLS,
    ]
    wells["aquifer_pas_code"] = wells["aquifer_pas_code"].astype("category")

    # National CGWB 2025 prevalence priors for PU prior-calibrated probability scaling
    targets = [
        ("nitrate", "Nitrate > 45 mg/L", 0.198),
        ("fluoride", "Fluoride > 1.5 mg/L", 0.085),
        ("uranium_ug_l", "Uranium > 30 µg/L", 0.068),
        ("arsenic_ug_l", "Arsenic > 10 µg/L", 0.035),
    ]
    well_coords_rad = np.radians(wells[["lat", "lon"]].to_numpy(dtype=float))
    results = {}
    for param, label, prior in targets:
        pos = hotspots[hotspots["parameter"].astype(str) == param]
        if len(pos) < 50:
            continue
        pos_tree = BallTree(np.radians(pos[["lat", "lon"]].to_numpy(dtype=float)), metric="haversine")
        dist_rad, _ = pos_tree.query(well_coords_rad, k=1)
        dist_km = dist_rad[:, 0] * base.EARTH_RADIUS_KM
        # Label CGWB wells within 10 km of a verified Pre-Monsoon 2024 hotspot as positive zone (y=1); >20 km as background (y=0); drop 10-20km buffer
        keep = (dist_km <= 10.0) | (dist_km >= 20.0)
        df_m = wells.loc[keep].copy().reset_index(drop=True)
        y = (dist_km[keep] <= 10.0).astype(int)

        X = df_m[phys_feats].copy()
        groups = df_m["district_group"].astype(str)
        gkf = GroupKFold(n_splits=5)
        oof = np.zeros(len(df_m), dtype=float)
        for tr_i, va_i in gkf.split(X, y, groups=groups):
            clf = LGBMClassifier(
                objective="binary", n_estimators=220, max_depth=5, num_leaves=23, learning_rate=0.05,
                min_child_samples=30, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
                reg_lambda=2.0, class_weight="balanced", random_state=base.SEED, n_jobs=4, verbosity=-1,
            )
            clf.fit(X.iloc[tr_i], y[tr_i])
            raw_p = clf.predict_proba(X.iloc[va_i])[:, 1]
            # Calibrate fold probabilities cleanly using Platt on out-of-sample logits -> keep raw ranking for AUC
            oof[va_i] = raw_p

        # Post-hoc Platt calibration evaluated via nested OOF
        oof_cal = np.zeros(len(df_m), dtype=float)
        for tr_i, va_i in gkf.split(X, y, groups=groups):
            lr = LogisticRegression().fit(oof[tr_i].reshape(-1, 1), y[tr_i])
            oof_cal[va_i] = lr.predict_proba(oof[va_i].reshape(-1, 1))[:, 1]

        auc = float(roc_auc_score(y, oof_cal))
        pr = float(average_precision_score(y, oof_cal))
        ece = _ece(y, oof_cal)

        # Fit once to inspect top physical feature importances
        full_clf = LGBMClassifier(
            objective="binary", n_estimators=220, max_depth=5, num_leaves=23, learning_rate=0.05,
            min_child_samples=30, subsample=0.8, subsample_freq=1, colsample_bytree=0.75,
            reg_lambda=2.0, class_weight="balanced", random_state=base.SEED, n_jobs=4, verbosity=-1,
        )
        full_clf.fit(X, y)
        gains = full_clf.booster_.feature_importance(importance_type="gain")
        top3 = [f for f, _ in sorted(zip(phys_feats, gains), key=lambda kv: kv[1], reverse=True)[:4]]
        print(f"| {label:19s} | {int(y.sum()):9d} | {auc:23.4f} | {pr:6.4f} | {ece:14.4f} | {', '.join(top3)} |", flush=True)
        results[param] = {
            "label": label, "positive_wells_10km": int(y.sum()), "background_wells_20km": int((y == 0).sum()),
            "district_cv_roc_auc": round(auc, 4), "district_cv_pr_auc": round(pr, 4),
            "district_cv_ece": round(ece, 4), "top_drivers": top3,
        }
    return results


def main():
    geo = pd.read_parquet(SCRATCH / "geophys_features_20127_wells.parquet")
    panel, _ = base.load_panel()
    panel["station_key"] = panel["station_key"].astype(str)
    panel = panel.merge(geo, on="station_key", how="left")

    pt_core = benchmark_point_models(panel, GEOPHYS_CORE, "Core 13 Geophysical Features")
    clf_res = benchmark_bis_classifiers(panel, GEOPHYS_CORE)
    pod_res = benchmark_podgorski_hotspot_models(geo)

    print("\n=== 3C. Mondrian (Regime-Stratified) Conformal Intervals vs v2 Empirical & v3 Split-CQR ===", flush=True)
    print("| Target | Nominal | Holdout Coverage | Mondrian Width | v2 Empirical Width | Width Change vs v2 |", flush=True)
    print("|---|---:|---:|---:|---:|---:|", flush=True)
    for t in ("hardness", "tds", "chloride", "ph"):
        mc = pt_core[t]["mondrian_conformal"]
        if mc:
            print(f"| {t:10s} | 80% | {mc['coverage']*100:15.2f}% | {mc['median_width']:14.3f} | {mc['v2_median_width']:18.3f} | {mc['width_change_pct']:+17.2f}% |", flush=True)

    summary = {"point_v4_core": pt_core, "bis_classifiers_v4": clf_res, "podgorski_spatial_screening": pod_res}
    (SCRATCH / "phase3_benchmark_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print("\nSaved benchmark summary to scratch/phase3_benchmark_summary.json", flush=True)


if __name__ == "__main__":
    main()
