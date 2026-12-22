from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timedelta, timezone
import gzip
import io
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import threading
import time
import xml.etree.ElementTree as ET

import httpx
import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from sklearn.metrics import mean_absolute_error
from sklearn.model_selection import GroupKFold

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.config import OPENAQ_API_KEY
from lifecheckai.backend.app.utils.rules import haversine_km

# Preserved 4-metro dict for backward compatibility with existing unit tests.
CITIES = {
    "Delhi": (28.6139, 77.2090),
    "Mumbai": (19.0760, 72.8777),
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
}

# 24 pan-India cities spanning all major Indian airsheds with verified OpenAQ S3 archives.
# Format: city -> (lat, lon, verified_openaq_location_id, fallback_station_name)
PAN_INDIA_CITIES: dict[str, tuple[float, float, int, str]] = {
    "Delhi": (28.6139, 77.2090, 17, "R K Puram, Delhi - DPCC"),
    "Mumbai": (19.0760, 72.8777, 6943, "Mahape, Navi Mumbai - MPCB"),
    "Bengaluru": (12.9716, 77.5946, 5548, "BTM Layout, Bengaluru - CPCB"),
    "Chennai": (13.0827, 80.2707, 2586, "Manali, Chennai - CPCB"),
    "Kolkata": (22.5726, 88.3639, 5614, "Padmapukur, Howrah - WBPCB"),
    "Hyderabad": (17.3850, 78.4867, 407, "Zoo Park, Hyderabad - TSPCB"),
    "Pune": (18.5204, 73.8567, 11609, "Mhada Colony, Pune - IITM"),
    "Ahmedabad": (23.0225, 72.5714, 5631, "Maninagar, Ahmedabad - GPCB"),
    "Jaipur": (26.9124, 75.7873, 5612, "Shastri Nagar, Jaipur - RSPCB"),
    "Lucknow": (26.8467, 80.9462, 2456, "Talkatora District Industries Center, Lucknow - CPCB"),
    "Patna": (25.5941, 85.1376, 5652, "IGSC Planetarium Complex, Patna - BSPCB"),
    "Chandigarh": (30.7333, 76.7794, 10914, "Sector-25, Chandigarh - CPCC"),
    "Kanpur": (26.4499, 80.3319, 5662, "Nehru Nagar, Kanpur - UPPCB"),
    "Varanasi": (25.3176, 82.9739, 5590, "Ardhali Bazar, Varanasi - UPPCB"),
    "Bhopal": (23.2599, 77.4126, 5632, "Sector-D Industrial Area, Mandideep - MPPCB"),
    "Indore": (22.7196, 75.8577, 5603, "Sector-2 Industrial Area, Pithampur - MPPCB"),
    "Nagpur": (21.1458, 79.0882, 5621, "Opp GPO Civil Lines, Nagpur - MPCB"),
    "Guwahati": (26.1445, 91.7362, 10903, "Railway Colony, Guwahati - APCB"),
    "Bhubaneswar": (20.2961, 85.8245, 3409505, "Lingraj Mandir, Bhubaneswar - OSPCB"),
    "Visakhapatnam": (17.6868, 83.2185, 5628, "GVM Corporation, Visakhapatnam - APPCB"),
    "Kochi": (9.9312, 76.2673, 6966, "Udyogamandal, Eloor - Kerala PCB"),
    "Surat": (21.1702, 72.8311, 3409371, "Science Center, Surat - SMC"),
    "Amritsar": (31.6340, 74.8723, 5551, "Golden Temple, Amritsar - PPCB"),
    "Raipur": (21.2514, 81.6296, 3409361, "AIIMS, Raipur - CECB"),
}

OPENAQ_URL = "https://api.openaq.org/v3"
OPENAQ_S3_URL = "https://openaq-data-archive.s3.amazonaws.com"
S3_NS = {"s3": "http://s3.amazonaws.com/doc/2006-03-01/"}
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"

MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "aqi_bias_model.joblib"
METRICS_PATH = Path(__file__).resolve().parents[1] / "models" / "aqi_bias_metrics.json"
MODEL_VERSION = "aqi-pm25-residual-lightgbm-v2"

# Open-Meteo Historical Forecast provides continuous BLH from 2025-01-01 onward.
DEFAULT_YEARS = (2025, 2026)
MAX_PLAUSIBLE_PM25 = 1500.0

AIR_FIELDS = [
    "pm2_5",
    "pm10",
    "nitrogen_dioxide",
    "ozone",
    "sulphur_dioxide",
    "carbon_monoxide",
    "dust",
    "aerosol_optical_depth",
]
WEATHER_FIELDS = [
    "temperature_2m",
    "relative_humidity_2m",
    "wind_speed_10m",
    "wind_direction_10m",
    "boundary_layer_height",
    "surface_pressure",
]
DERIVED_FIELDS = [
    "wind_u",
    "wind_v",
    "ventilation_index",
    "pm_ratio",
    "latitude",
    "longitude",
    "local_hour_sin",
    "local_hour_cos",
    "day_of_year_sin",
    "day_of_year_cos",
]
FEATURES = [*AIR_FIELDS, *WEATHER_FIELDS, *DERIVED_FIELDS]
OPENAQ_PARAMETER_PM25 = 2


class FeedError(RuntimeError):
    pass


def _payload(response: httpx.Response, provider: str) -> dict:
    if response.status_code == 429:
        raise FeedError(f"{provider} rate limit reached. Retry after the provider resets its quota.")
    if response.status_code in (401, 403):
        raise FeedError(f"{provider} denied access. Check the configured API credentials and permissions.")
    if not response.is_success:
        raise FeedError(f"{provider} returned HTTP {response.status_code}.")
    try:
        payload = response.json()
    except ValueError as exc:
        raise FeedError(f"{provider} returned invalid JSON.") from exc
    if not isinstance(payload, dict):
        raise FeedError(f"{provider} returned an unexpected response.")
    return payload


def _fetch_with_retry(
    client: httpx.Client, url: str, provider: str, retries: int = 4, **kwargs,
) -> httpx.Response:
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            response = client.get(url, **kwargs)
            if response.status_code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(min(2.0 * (2 ** attempt), 15.0))
                continue
            return response
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt < retries - 1:
                time.sleep(min(1.5 * (2 ** attempt), 10.0))
                continue
    raise FeedError(f"{provider} could not be reached ({type(last_exc).__name__}).") from last_exc


def _list_s3_keys(client: httpx.Client, prefix: str) -> list[str]:
    keys: list[str] = []
    token: str | None = None
    while True:
        params = {"list-type": "2", "prefix": prefix, "max-keys": "1000"}
        if token:
            params["continuation-token"] = token
        response = _fetch_with_retry(client, f"{OPENAQ_S3_URL}/", "OpenAQ-S3", params=params)
        if not response.is_success:
            raise FeedError(f"OpenAQ-S3 list returned HTTP {response.status_code} for {prefix}.")
        root = ET.fromstring(response.text)
        for item in root.findall("s3:Contents/s3:Key", S3_NS):
            if item.text and item.text.endswith(".csv.gz"):
                keys.append(item.text)
        truncated = root.findtext("s3:IsTruncated", default="false", namespaces=S3_NS)
        if truncated.lower() != "true":
            break
        token = root.findtext("s3:NextContinuationToken", default="", namespaces=S3_NS)
        if not token:
            break
    return keys


def _parse_s3_csv_gz(raw_bytes: bytes) -> tuple[list[tuple[str, float]], float | None, float | None, str | None]:
    try:
        text = gzip.decompress(raw_bytes).decode("utf-8", errors="replace")
    except OSError:
        return [], None, None, None
    if not text.strip():
        return [], None, None, None
    reader = csv.reader(io.StringIO(text))
    header = next(reader, None)
    if not header:
        return [], None, None, None
    idx = {name.strip(): i for i, name in enumerate(header)}
    i_dt = idx.get("datetime")
    i_param = idx.get("parameter")
    i_val = idx.get("value")
    if i_dt is None or i_param is None or i_val is None:
        return [], None, None, None
    i_units = idx.get("units")
    i_lat = idx.get("lat")
    i_lon = idx.get("lon")
    i_loc = idx.get("location")

    rows: list[tuple[str, float]] = []
    station_lat = station_lon = station_label = None
    for row in reader:
        if len(row) <= max(i_dt, i_param, i_val):
            continue
        if row[i_param].strip().lower() != "pm25":
            continue
        if i_units is not None and i_units < len(row):
            u = row[i_units].strip().lower().replace("µ", "u").replace("μ", "u").replace("³", "3")
            if u not in ("ug/m3", "ug/m^3", ""):
                continue
        try:
            val = float(row[i_val])
        except ValueError:
            continue
        if not (0.0 <= val <= MAX_PLAUSIBLE_PM25):
            continue
        rows.append((row[i_dt], val))
        if station_lat is None and i_lat is not None and i_lat < len(row):
            try:
                station_lat = float(row[i_lat])
            except ValueError:
                pass
        if station_lon is None and i_lon is not None and i_lon < len(row):
            try:
                station_lon = float(row[i_lon])
            except ValueError:
                pass
        if station_label is None and i_loc is not None and i_loc < len(row) and row[i_loc].strip():
            station_label = row[i_loc].strip()
    return rows, station_lat, station_lon, station_label


def _fetch_s3_station_hourly(
    location_id: int,
    years: tuple[int, ...],
    max_workers: int = 32,
) -> tuple[pd.DataFrame, float | None, float | None, str | None]:
    limits = httpx.Limits(max_connections=max_workers + 4, max_keepalive_connections=max_workers)
    with httpx.Client(timeout=25.0, limits=limits) as client:
        all_keys: list[str] = []
        for year in years:
            all_keys.extend(_list_s3_keys(client, f"records/csv.gz/locationid={location_id}/year={year}/"))
        if not all_keys:
            return pd.DataFrame(columns=["time", "actual_pm25"]), None, None, None

        def _download(key: str) -> tuple[list[tuple[str, float]], float | None, float | None, str | None]:
            resp = _fetch_with_retry(client, f"{OPENAQ_S3_URL}/{key}", "OpenAQ-S3")
            if not resp.is_success:
                return [], None, None, None
            return _parse_s3_csv_gz(resp.content)

        all_rows: list[tuple[str, float]] = []
        station_lat = station_lon = station_label = None
        with ThreadPoolExecutor(max_workers=max_workers) as pool:
            futures = [pool.submit(_download, key) for key in all_keys]
            for fut in as_completed(futures):
                part, lat, lon, label = fut.result()
                if station_lat is None and lat is not None:
                    station_lat = lat
                if station_lon is None and lon is not None:
                    station_lon = lon
                if station_label is None and label is not None:
                    station_label = label
                if part:
                    all_rows.extend(part)

    if not all_rows:
        return pd.DataFrame(columns=["time", "actual_pm25"]), station_lat, station_lon, station_label
    df = pd.DataFrame(all_rows, columns=["raw_dt", "actual_pm25"])
    ts = pd.to_datetime(df["raw_dt"], utc=True, errors="coerce", format="mixed")
    valid = ts.notna() & np.isfinite(df["actual_pm25"])
    df = pd.DataFrame({"time": (ts[valid] + pd.Timedelta(minutes=30)).dt.floor("h"), "actual_pm25": df.loc[valid, "actual_pm25"]})
    hourly = df.groupby("time", as_index=False)["actual_pm25"].mean().sort_values("time")
    return hourly, station_lat, station_lon, station_label


def _open_meteo_hourly_range(
    client: httpx.Client,
    url: str,
    lat: float,
    lon: float,
    fields: list[str],
    start_date: str,
    end_date: str,
) -> pd.DataFrame:
    response = _fetch_with_retry(
        client,
        url,
        "Open-Meteo",
        params={
            "latitude": round(lat, 4),
            "longitude": round(lon, 4),
            "timezone": "GMT",
            "hourly": ",".join(fields),
            "start_date": start_date,
            "end_date": end_date,
        },
    )
    hourly = _payload(response, "Open-Meteo").get("hourly") or {}
    if not hourly.get("time"):
        raise FeedError(f"Open-Meteo returned no hourly timestamps for {url} ({start_date}..{end_date}).")
    data: dict[str, object] = {"time": hourly["time"]}
    for field in fields:
        data[field] = hourly.get(field, [np.nan] * len(hourly["time"]))
    frame = pd.DataFrame(data)
    frame["time"] = pd.to_datetime(frame["time"], utc=True, errors="coerce", format="mixed")
    frame[fields] = frame[fields].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return frame.dropna(subset=["time"]).drop_duplicates("time")


def _fetch_open_meteo_for_years(
    client: httpx.Client,
    lat: float,
    lon: float,
    years: tuple[int, ...],
    end_utc: datetime,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    air_parts: list[pd.DataFrame] = []
    weather_parts: list[pd.DataFrame] = []
    max_date = (end_utc - timedelta(days=1)).date()
    for year in years:
        y_start = datetime(year, 1, 1, tzinfo=timezone.utc).date()
        y_end = min(datetime(year, 12, 31, tzinfo=timezone.utc).date(), max_date)
        if y_start > y_end:
            continue
        air_parts.append(
            _open_meteo_hourly_range(
                client, AIR_URL, lat, lon, AIR_FIELDS, y_start.isoformat(), y_end.isoformat(),
            )
        )
        weather_parts.append(
            _open_meteo_hourly_range(
                client, WEATHER_URL, lat, lon, WEATHER_FIELDS, y_start.isoformat(), y_end.isoformat(),
            )
        )
    if not air_parts or not weather_parts:
        raise FeedError("No Open-Meteo date chunks fetched.")
    air = pd.concat(air_parts, ignore_index=True).drop_duplicates("time").sort_values("time")
    weather = pd.concat(weather_parts, ignore_index=True).drop_duplicates("time").sort_values("time")
    return air, weather


_OPEN_METEO_LOCK = threading.Lock()


def _city_data_s3(
    client: httpx.Client,
    city: str,
    city_spec: tuple[float, float, int, str],
    years: tuple[int, ...],
    end_utc: datetime,
    cache_dir: Path | None = None,
) -> tuple[pd.DataFrame, dict]:
    city_lat, city_lon, location_id, fallback_name = city_spec
    cache_file = cache_dir / f"{city.lower()}_{location_id}_{years[0]}_{years[-1]}.parquet" if cache_dir else None
    meta_file = cache_dir / f"{city.lower()}_{location_id}_{years[0]}_{years[-1]}.meta.json" if cache_dir else None

    if cache_file and meta_file and cache_file.exists() and meta_file.exists():
        aligned = pd.read_parquet(cache_file)
        meta = json.loads(meta_file.read_text(encoding="utf-8"))
        return aligned, meta

    actual, slat, slon, slabel = _fetch_s3_station_hourly(location_id, years)
    if len(actual) < 240:
        raise FeedError(f"{city} (location {location_id}) has only {len(actual)} PM2.5 hours in S3 archive.")

    latitude = slat if slat is not None and 6.0 <= slat <= 38.0 else city_lat
    longitude = slon if slon is not None and 68.0 <= slon <= 98.0 else city_lon

    with _OPEN_METEO_LOCK:
        air, weather = _fetch_open_meteo_for_years(client, latitude, longitude, years, end_utc)
        time.sleep(0.25)
    aligned = actual.merge(air, on="time", validate="one_to_one").merge(weather, on="time", validate="one_to_one")
    aligned = aligned.dropna(subset=["pm2_5", "temperature_2m", "relative_humidity_2m", "wind_speed_10m"]).copy()
    if len(aligned) < 240:
        raise FeedError(f"{city} has fewer than 240 aligned OpenAQ+Open-Meteo hours ({len(aligned)}).")

    aligned["city"] = city
    aligned["latitude"] = latitude
    aligned["longitude"] = longitude
    meta = {
        "location_id": location_id,
        "station_name": slabel or fallback_name,
        "distance_km": round(haversine_km(city_lat, city_lon, latitude, longitude), 2),
        "latitude": round(latitude, 6),
        "longitude": round(longitude, 6),
        "matched_hours": int(len(aligned)),
        "first_utc": aligned["time"].min().isoformat(),
        "last_utc": aligned["time"].max().isoformat(),
        "blh_coverage_pct": round(float(aligned["boundary_layer_height"].notna().mean() * 100), 2),
    }

    if cache_file and meta_file:
        cache_dir.mkdir(parents=True, exist_ok=True)
        aligned.to_parquet(cache_file, index=False, compression="zstd")
        meta_file.write_text(json.dumps(meta, indent=2), encoding="utf-8")

    return aligned, meta


def build_feature_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """Compute the 24 physical + spatiotemporal features cleanly for training and inference."""
    data = frame.copy()
    if "latitude" not in data or data["latitude"].isna().all():
        lat_map = {c: spec[0] for c, spec in PAN_INDIA_CITIES.items()}
        data["latitude"] = data["city"].map(lat_map) if "city" in data else np.nan
    if "longitude" not in data or data["longitude"].isna().all():
        lon_map = {c: spec[1] for c, spec in PAN_INDIA_CITIES.items()}
        data["longitude"] = data["city"].map(lon_map) if "city" in data else np.nan

    for col in (*AIR_FIELDS, *WEATHER_FIELDS):
        if col not in data:
            data[col] = np.nan

    wind_rad = np.deg2rad(pd.to_numeric(data["wind_direction_10m"], errors="coerce"))
    wind_spd = pd.to_numeric(data["wind_speed_10m"], errors="coerce")
    blh = pd.to_numeric(data["boundary_layer_height"], errors="coerce")
    pm25 = pd.to_numeric(data["pm2_5"], errors="coerce")
    pm10 = pd.to_numeric(data["pm10"], errors="coerce")

    data["wind_u"] = -wind_spd * np.sin(wind_rad)
    data["wind_v"] = -wind_spd * np.cos(wind_rad)
    data["ventilation_index"] = blh * wind_spd
    data["pm_ratio"] = pm25 / (pm10 + 1.0)

    local_ts = pd.to_datetime(data["time"], utc=True, errors="coerce") + pd.Timedelta(hours=5, minutes=30)
    local_hour = local_ts.dt.hour + local_ts.dt.minute / 60.0
    day_of_year = local_ts.dt.day_of_year
    data["local_hour_sin"] = np.sin(2.0 * np.pi * local_hour / 24.0)
    data["local_hour_cos"] = np.cos(2.0 * np.pi * local_hour / 24.0)
    data["day_of_year_sin"] = np.sin(2.0 * np.pi * day_of_year / 365.25)
    data["day_of_year_cos"] = np.cos(2.0 * np.pi * day_of_year / 365.25)
    return data


def chronological_split(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    times = frame["time"].sort_values().unique()
    if len(times) < 5:
        raise FeedError("At least five distinct aligned hours are required for the chronological split.")
    cutoff = times[int(len(times) * 0.8)]
    return frame[frame["time"].lt(cutoff)], frame[frame["time"].ge(cutoff)]


def _make_regressor(n_samples: int) -> LGBMRegressor:
    # Keep tree capacity appropriately scaled for small unit-test fixtures vs full 200k+ dataset.
    if n_samples < 5000:
        return LGBMRegressor(
            objective="regression_l1",
            n_estimators=150,
            num_leaves=15,
            learning_rate=0.05,
            reg_lambda=1.0,
            random_state=42,
            n_jobs=2,
            verbosity=-1,
        )
    return LGBMRegressor(
        objective="regression_l1",
        n_estimators=350,
        num_leaves=31,
        max_depth=6,
        learning_rate=0.05,
        min_child_samples=50,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        reg_lambda=2.0,
        random_state=42,
        n_jobs=4,
        verbosity=-1,
    )


def _evaluate_leave_one_city_out(data: pd.DataFrame) -> dict:
    cities = sorted(data["city"].dropna().unique().tolist())
    if len(cities) < 3:
        return {}

    splitter = GroupKFold(n_splits=len(cities))
    oof_pred = np.full(len(data), np.nan, dtype=float)
    per_city: dict[str, dict] = {}

    for train_idx, val_idx in splitter.split(data, groups=data["city"]):
        train_fold = data.iloc[train_idx]
        val_fold = data.iloc[val_idx]
        held_city = str(val_fold["city"].iloc[0])

        model = _make_regressor(len(train_fold))
        model.fit(train_fold[FEATURES], train_fold["actual_pm25"] - train_fold["pm2_5"])
        corrected = np.maximum(0.0, val_fold["pm2_5"].to_numpy() + model.predict(val_fold[FEATURES]))
        oof_pred[val_idx] = corrected

        raw_mae = float(mean_absolute_error(val_fold["actual_pm25"], val_fold["pm2_5"]))
        corr_mae = float(mean_absolute_error(val_fold["actual_pm25"], corrected))
        red_pct = 100.0 * (raw_mae - corr_mae) / raw_mae if raw_mae > 0 else 0.0
        per_city[held_city] = {
            "samples": int(len(val_fold)),
            "raw_mae": round(raw_mae, 3),
            "corrected_mae": round(corr_mae, 3),
            "mae_reduction_pct": round(red_pct, 2),
            "improved": corr_mae < raw_mae,
        }

    overall_raw = float(mean_absolute_error(data["actual_pm25"], data["pm2_5"]))
    overall_corr = float(mean_absolute_error(data["actual_pm25"], oof_pred))
    overall_red = 100.0 * (overall_raw - overall_corr) / overall_raw if overall_raw > 0 else 0.0
    improved_count = sum(1 for item in per_city.values() if item["improved"])
    return {
        "n_cities": len(cities),
        "cities_improved": improved_count,
        "improved_fraction": round(improved_count / len(cities), 4),
        "raw_mae": round(overall_raw, 3),
        "corrected_mae": round(overall_corr, 3),
        "mae_reduction_pct": round(overall_red, 2),
        "per_city": per_city,
    }


def _fit_bias_model(frame: pd.DataFrame, run_spatial_cv: bool = False) -> tuple[LGBMRegressor, dict]:
    data = build_feature_frame(frame).sort_values("time").reset_index(drop=True)
    train, test = chronological_split(data)

    temporal_model = _make_regressor(len(train))
    temporal_model.fit(train[FEATURES], train["actual_pm25"] - train["pm2_5"])
    corrected = np.maximum(0.0, test["pm2_5"].to_numpy() + temporal_model.predict(test[FEATURES]))
    raw_mae = float(mean_absolute_error(test["actual_pm25"], test["pm2_5"]))
    corrected_mae = float(mean_absolute_error(test["actual_pm25"], corrected))
    temporal_reduction = 100.0 * (raw_mae - corrected_mae) / raw_mae if raw_mae else None

    spatial_cv = _evaluate_leave_one_city_out(data) if run_spatial_cv else {}

    # Refit final production model on all aligned data (for full multi-season datasets).
    final_model = temporal_model
    if run_spatial_cv and len(data) >= 5000:
        final_model = _make_regressor(len(data))
        final_model.fit(data[FEATURES], data["actual_pm25"] - data["pm2_5"])

    gain = final_model.booster_.feature_importance(importance_type="gain")
    total_gain = float(np.sum(gain)) or 1.0
    feature_importance = {
        feat: round(float(val) / total_gain, 4)
        for feat, val in sorted(zip(FEATURES, gain), key=lambda kv: kv[1], reverse=True)
    }

    pan_india_eligible = bool(
        spatial_cv
        and spatial_cv.get("mae_reduction_pct", 0.0) >= 5.0
        and spatial_cv.get("improved_fraction", 0.0) >= 0.70
        and (temporal_reduction or 0.0) >= 5.0
    )

    metrics = {
        "raw_mae": round(raw_mae, 4),
        "corrected_mae": round(corrected_mae, 4),
        "mae_reduction_pct": round(temporal_reduction, 2) if temporal_reduction is not None else None,
        "train_samples": int(len(train)),
        "test_samples": int(len(test)),
        "total_samples": int(len(data)),
        "train_last_utc": train["time"].max().isoformat(),
        "test_first_utc": test["time"].min().isoformat(),
        "spatial_cv": spatial_cv,
        "pan_india_eligible": pan_india_eligible,
        "feature_importance_gain_share": feature_importance,
    }
    return final_model, metrics


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train pan-India LightGBM PM2.5 bias-correction model (v2).")
    parser.add_argument("--years", nargs="+", type=int, default=list(DEFAULT_YEARS), help="Archive years to fetch.")
    parser.add_argument("--cache-dir", type=Path, default=None, help="Optional directory to cache station parquet files.")
    parser.add_argument("--cities", nargs="+", default=None, help="Optional subset of city names to train on.")
    args = parser.parse_args(argv)

    years = tuple(sorted(set(args.years)))
    selected = (
        {k: v for k, v in PAN_INDIA_CITIES.items() if k in set(args.cities)}
        if args.cities
        else PAN_INDIA_CITIES
    )
    end_utc = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    frames: list[pd.DataFrame] = []
    stations: dict[str, dict] = {}
    skipped: dict[str, str] = {}

    try:
        with httpx.Client(timeout=30.0) as client:
            completed = 0

            def _load_one(item: tuple[str, tuple[float, float, int, str]]):
                city, spec = item
                return city, _city_data_s3(client, city, spec, years, end_utc, cache_dir=args.cache_dir)

            with ThreadPoolExecutor(max_workers=4) as city_pool:
                future_map = {city_pool.submit(_load_one, item): item[0] for item in selected.items()}
                for fut in as_completed(future_map):
                    city = future_map[fut]
                    completed += 1
                    try:
                        _, (df_city, meta) = fut.result()
                        frames.append(df_city)
                        stations[city] = meta
                        print(
                            f"[{completed:02d}/{len(selected):02d}] {city:14s}: {meta['matched_hours']:6d} hrs "
                            f"| BLH {meta['blh_coverage_pct']:5.1f}% | {meta['station_name']}",
                            flush=True,
                        )
                    except FeedError as exc:
                        skipped[city] = str(exc)
                        print(f"[{completed:02d}/{len(selected):02d}] {city:14s}: SKIPPED ({exc})", file=sys.stderr, flush=True)

        if len(frames) < 4:
            raise FeedError(f"Only {len(frames)} cities succeeded; need at least 4 for pan-India training.")

        combined = pd.concat(frames, ignore_index=True)
        print(f"\nTraining v2 model on {len(combined):,} station-hours across {len(stations)} cities...", flush=True)
        model, metrics = _fit_bias_model(combined, run_spatial_cv=True)

        trained_at = datetime.now(timezone.utc).isoformat()
        bundle = {
            "model": model,
            "model_version": MODEL_VERSION,
            "trained_at": trained_at,
            "feature_columns": FEATURES,
            "target": "actual_pm25 - openmeteo_pm25",
            "data_source": "OpenAQ public AWS S3 archive (openaq-data-archive) + Open-Meteo CAMS & Historical Forecast",
            "time_alignment": "Nearest UTC model hour to each OpenAQ measurement timestamp (+30 min floor)",
            "years": list(years),
            "window_start_utc": combined["time"].min().isoformat(),
            "window_end_utc_exclusive": end_utc.isoformat(),
            "pan_india_eligible": metrics["pan_india_eligible"],
            "stations": stations,
            "skipped_cities": skipped,
            "metrics": metrics,
        }

        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(dir=MODEL_PATH.parent, prefix=".aqi-model-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                joblib.dump(bundle, stream, compress=3)
            temporary.replace(MODEL_PATH)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

        manifest = {k: v for k, v in bundle.items() if k != "model"}
        manifest["artifact_bytes"] = MODEL_PATH.stat().st_size
        METRICS_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    except (FeedError, ValueError, OSError) as exc:
        print(f"AQI training unavailable. {exc}", file=sys.stderr)
        return 1

    spatial = metrics.get("spatial_cv") or {}
    print("\n=== Phase 1 AQI Bias v2 Results ===")
    print(f"Artifact: {MODEL_PATH} ({MODEL_PATH.stat().st_size:,} bytes)")
    print(f"Pan-India eligible: {metrics['pan_india_eligible']}")
    print("| Split | Raw CAMS MAE (µg/m³) | Corrected ML MAE (µg/m³) | MAE Reduction |")
    print("|---|---:|---:|---:|")
    print(f"| Temporal 80/20 Holdout | {metrics['raw_mae']:.2f} | {metrics['corrected_mae']:.2f} | {metrics['mae_reduction_pct']:.1f}% |")
    if spatial:
        print(
            f"| Leave-One-City-Out Spatial CV ({spatial['cities_improved']}/{spatial['n_cities']} cities improved) "
            f"| {spatial['raw_mae']:.2f} | {spatial['corrected_mae']:.2f} | {spatial['mae_reduction_pct']:.1f}% |"
        )
    print("\nTop 10 Features by Gain Share:")
    for feat, share in list(metrics["feature_importance_gain_share"].items())[:10]:
        print(f"  {feat:24s}: {share * 100:5.2f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
