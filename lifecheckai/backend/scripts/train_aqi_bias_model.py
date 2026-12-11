from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import httpx
import joblib
import numpy as np
import pandas as pd
from lightgbm import LGBMRegressor
from sklearn.metrics import mean_absolute_error

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.config import OPENAQ_API_KEY
from lifecheckai.backend.app.utils.rules import haversine_km

CITIES = {
    "Delhi": (28.6139, 77.2090),
    "Mumbai": (19.0760, 72.8777),
    "Bengaluru": (12.9716, 77.5946),
    "Chennai": (13.0827, 80.2707),
}
OPENAQ_URL = "https://api.openaq.org/v3"
AIR_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
WEATHER_URL = "https://historical-forecast-api.open-meteo.com/v1/forecast"
MODEL_PATH = Path(__file__).resolve().parents[1] / "models" / "aqi_bias_model.joblib"
MODEL_VERSION = "aqi-pm25-residual-lightgbm-v1"
LOOKBACK_DAYS = 60
AIR_FIELDS = ["pm2_5", "pm10", "nitrogen_dioxide", "ozone"]
WEATHER_FIELDS = ["temperature_2m", "relative_humidity_2m", "wind_speed_10m", "wind_direction_10m"]
FEATURES = [*AIR_FIELDS, *WEATHER_FIELDS, "city_code", "local_hour_sin", "local_hour_cos"]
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


def _fetch(client: httpx.Client, url: str, provider: str, **kwargs) -> httpx.Response:
    try:
        return client.get(url, **kwargs)
    except httpx.RequestError as exc:
        raise FeedError(f"{provider} could not be reached ({type(exc).__name__}).") from exc


def _station_sensors(client: httpx.Client, lat: float, lon: float, headers: dict):
    response = _fetch(
        client, f"{OPENAQ_URL}/locations", "OpenAQ", headers=headers,
        params={"coordinates": f"{lat},{lon}", "radius": 25000, "parameters_id": OPENAQ_PARAMETER_PM25, "limit": 20},
    )
    candidates = []
    for station in _payload(response, "OpenAQ").get("results") or []:
        coords = station.get("coordinates") or {}
        latitude, longitude = coords.get("latitude"), coords.get("longitude")
        if station.get("isMobile") or not isinstance(latitude, (int, float)) or not isinstance(longitude, (int, float)):
            continue
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            continue
        distance = haversine_km(lat, lon, latitude, longitude)
        if distance > 25:
            continue
        for sensor in station.get("sensors") or []:
            parameter = sensor.get("parameter") or {}
            units = (parameter.get("units") or "").lower().replace("µ", "u").replace("μ", "u").replace("³", "3")
            if parameter.get("id") == OPENAQ_PARAMETER_PM25 and units == "ug/m3" and sensor.get("id") is not None:
                candidates.append((distance, latitude, longitude, sensor["id"], station.get("name")))
    return sorted(candidates, key=lambda candidate: (candidate[0], candidate[3]))[:5]


def _open_aq_hourly(
    client: httpx.Client, sensor_id: int, start: datetime, end: datetime, headers: dict,
) -> pd.DataFrame:
    base_url = f"{OPENAQ_URL}/sensors/{sensor_id}"
    url = f"{base_url}/hours"
    measurements = []
    for page in range(1, 11):
        params = {
            "datetime_from": start.isoformat(), "datetime_to": end.isoformat(), "limit": 1000, "page": page,
        }
        response = _fetch(client, url, "OpenAQ", headers=headers, params=params)
        if page == 1 and response.status_code in (404, 405, 410):
            url = f"{base_url}/measurements/hourly"
            response = _fetch(client, url, "OpenAQ", headers=headers, params=params)
        if response.status_code == 404:
            break
        payload = _payload(response, "OpenAQ")
        rows = payload.get("results") or []
        for row in rows:
            period = row.get("period") or {}
            starts = (period.get("datetimeFrom") or {}).get("utc")
            ends = (period.get("datetimeTo") or {}).get("utc")
            measurements.append((starts, ends, row.get("value")))
        page_size = (payload.get("meta") or {}).get("limit") or params["limit"]
        if len(rows) < int(page_size):
            break

    frame = pd.DataFrame(measurements, columns=["time", "end", "actual_pm25"])
    starts = pd.to_datetime(frame["time"], utc=True, errors="coerce", format="mixed")
    ends = pd.to_datetime(frame["end"], utc=True, errors="coerce", format="mixed")
    frame["time"] = starts.fillna(ends - pd.Timedelta(hours=1))
    frame["actual_pm25"] = pd.to_numeric(frame["actual_pm25"], errors="coerce")
    valid = (
        frame["time"].ge(start) & frame["time"].lt(end) &
        frame["actual_pm25"].ge(0) & np.isfinite(frame["actual_pm25"])
    )
    aligned = frame.loc[valid].copy()
    aligned["time"] = (aligned["time"] + pd.Timedelta(minutes=30)).dt.floor("h")
    return aligned.groupby("time", as_index=False)["actual_pm25"].mean()


def _open_meteo_hourly(
    client: httpx.Client, url: str, lat: float, lon: float, fields: list[str], **interval,
) -> pd.DataFrame:
    response = _fetch(
        client, url, "Open-Meteo",
        params={
            "latitude": lat, "longitude": lon, "timezone": "GMT", "hourly": ",".join(fields), **interval,
        },
    )
    hourly = _payload(response, "Open-Meteo").get("hourly") or {}
    if not hourly.get("time") or any(field not in hourly for field in fields):
        raise FeedError("Open-Meteo returned incomplete hourly variables.")
    frame = pd.DataFrame({name: hourly[name] for name in ["time", *fields]})
    frame["time"] = pd.to_datetime(frame["time"], utc=True, errors="coerce", format="mixed")
    frame[fields] = frame[fields].apply(pd.to_numeric, errors="coerce").replace([np.inf, -np.inf], np.nan)
    return frame.dropna(subset=["time"]).drop_duplicates("time")


def _city_data(
    client: httpx.Client, city: str, coords: tuple[float, float], start: datetime, end: datetime, headers: dict,
) -> tuple[pd.DataFrame, dict]:
    for distance, latitude, longitude, sensor_id, station_name in _station_sensors(client, *coords, headers):
        actual = _open_aq_hourly(client, sensor_id, start, end, headers)
        if len(actual) < 24:
            continue
        air = _open_meteo_hourly(client, AIR_URL, latitude, longitude, AIR_FIELDS, past_days=LOOKBACK_DAYS)
        weather = _open_meteo_hourly(
            client, WEATHER_URL, latitude, longitude, WEATHER_FIELDS,
            start_date=start.date().isoformat(), end_date=(end - timedelta(days=1)).date().isoformat(),
        )
        aligned = actual.merge(air, on="time", validate="one_to_one").merge(weather, on="time", validate="one_to_one")
        aligned = aligned.dropna(subset=["pm2_5"])
        if len(aligned) >= 24:
            return aligned.assign(city=city), {
                "sensor_id": sensor_id, "station_name": station_name, "distance_km": round(distance, 2),
                "latitude": latitude, "longitude": longitude, "matched_hours": len(aligned),
            }
    raise FeedError(f"{city} has fewer than 24 aligned hours from a nearby OpenAQ PM2.5 sensor.")


def chronological_split(frame: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    times = frame["time"].sort_values().unique()
    if len(times) < 5:
        raise FeedError("At least five distinct aligned hours are required for the chronological split.")
    cutoff = times[int(len(times) * 0.8)]
    return frame[frame["time"].lt(cutoff)], frame[frame["time"].ge(cutoff)]


def _fit_bias_model(frame: pd.DataFrame) -> tuple[LGBMRegressor, dict]:
    city_codes = {city: code for code, city in enumerate(CITIES)}
    local_hour = (frame["time"] + pd.Timedelta(hours=5, minutes=30)).dt.hour
    data = frame.assign(
        city_code=frame["city"].map(city_codes),
        local_hour_sin=np.sin(2 * np.pi * local_hour / 24),
        local_hour_cos=np.cos(2 * np.pi * local_hour / 24),
    ).sort_values("time")
    train, test = chronological_split(data)
    model = LGBMRegressor(
        objective="regression_l1", n_estimators=150, num_leaves=15, learning_rate=0.05,
        reg_lambda=1.0, random_state=42, n_jobs=2, verbosity=-1,
    )
    model.fit(train[FEATURES], train["actual_pm25"] - train["pm2_5"])
    corrected = np.maximum(0, test["pm2_5"] + model.predict(test[FEATURES]))
    raw_mae = float(mean_absolute_error(test["actual_pm25"], test["pm2_5"]))
    corrected_mae = float(mean_absolute_error(test["actual_pm25"], corrected))
    return model, {
        "raw_mae": raw_mae, "corrected_mae": corrected_mae,
        "mae_reduction_pct": 100 * (raw_mae - corrected_mae) / raw_mae if raw_mae else None,
        "train_samples": len(train), "test_samples": len(test),
        "train_last_utc": train["time"].max().isoformat(), "test_first_utc": test["time"].min().isoformat(),
        "city_codes": city_codes,
    }


def main() -> int:
    if not OPENAQ_API_KEY:
        print("AQI training requires OPENAQ_API_KEY in the environment or backend .env.", file=sys.stderr)
        return 1

    end = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    start = end - timedelta(days=LOOKBACK_DAYS)
    headers = {"X-API-Key": OPENAQ_API_KEY}
    try:
        with httpx.Client(timeout=20.0) as client:
            city_data = [_city_data(client, city, coords, start, end, headers) for city, coords in CITIES.items()]
        frames, stations = zip(*city_data)
        model, metrics = _fit_bias_model(pd.concat(frames, ignore_index=True))
        bundle = {
            "model": model, "model_version": MODEL_VERSION, "trained_at": datetime.now(timezone.utc).isoformat(),
            "feature_columns": FEATURES, "target": "actual_pm25 - openmeteo_pm25",
            "time_alignment": "Nearest UTC model hour to the beginning of each OpenAQ measurement period",
            "window_start_utc": start.isoformat(), "window_end_utc_exclusive": end.isoformat(),
            "stations": dict(zip(CITIES, stations)), "metrics": metrics,
        }
        MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary = None
        try:
            with NamedTemporaryFile(dir=MODEL_PATH.parent, prefix=".aqi-model-", suffix=".tmp", delete=False) as stream:
                temporary = Path(stream.name)
                joblib.dump(bundle, stream)
            temporary.replace(MODEL_PATH)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    except (FeedError, ValueError, OSError) as exc:
        print(f"AQI training unavailable. {exc}", file=sys.stderr)
        return 1

    reduction = metrics["mae_reduction_pct"]
    formatted_reduction = f"{reduction:.1f}%" if reduction is not None else "N/A"
    print("| Model | Holdout MAE (µg/m³) | MAE reduction |")
    print("|---|---:|---:|")
    print(f"| Raw Open-Meteo | {metrics['raw_mae']:.2f} | — |")
    print(f"| Bias-corrected ML | {metrics['corrected_mae']:.2f} | {formatted_reduction} |")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
