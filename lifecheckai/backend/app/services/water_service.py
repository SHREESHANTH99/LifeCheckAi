from __future__ import annotations

import re
from difflib import SequenceMatcher, get_close_matches
from functools import lru_cache
from pathlib import Path
from statistics import mean
from threading import Lock
from typing import Any

import pandas as pd
import numpy as np

from lifecheckai.backend.app.utils.parser import CITY_TO_STATE, extract_state_from_text
from lifecheckai.backend.app.utils.rules import haversine_km

DATA_PATH = Path(__file__).resolve().parents[2] / "data"
DATA_GLOB = "water_quality_clean_*.csv"
STATIONS_PATH = DATA_PATH / "stations_geocoded.parquet"
CPCB_INDEX_PATH = DATA_PATH / "cpcb_groundwater_verified_v1.parquet"

PARAM_NAMES = [
    "temperature",
    "ph",
    "conductivity",
    "bod",
    "nitrate",
    "fecal_coliform",
    "total_coliform",
    "tds",
    "fluoride",
    "arsenic",
]

PARAMETER_COLUMN_MAP = {
    "temperature": "Temp_Mean",
    "ph": "pH_Mean",
    "conductivity": "Conductivity_Mean",
    "bod": "BOD_Mean",
    "nitrate": "NitrateN_NitriteN_Mean",
    "fecal_coliform": "Fecal_Coliform_Mean",
    "total_coliform": "Total_Coliform_Mean",
    "tds": "TDS_Mean",
    "fluoride": "Fluoride_Mean",
    "arsenic": "Arsenic_Mean",
}

PARAMETER_RANGE_COLUMN_MAP = {
    "temperature": ("Temp_Min_C", "Temp_Max_C"),
    "ph": ("pH_Min", "pH_Max"),
    "conductivity": ("Conductivity_Min", "Conductivity_Max"),
    "bod": ("BOD_Min", "BOD_Max"),
    "nitrate": ("NitrateN_NitriteN_Min", "NitrateN_NitriteN_Max"),
    "fecal_coliform": ("Fecal_Coliform_Min", "Fecal_Coliform_Max"),
    "total_coliform": ("Total_Coliform_Min", "Total_Coliform_Max"),
    "tds": ("TDS_Min", "TDS_Max"),
    "fluoride": ("Fluoride_Min", "Fluoride_Max"),
    "arsenic": ("Arsenic_Min", "Arsenic_Max"),
}

NITRATE_AS_NO3_COLUMNS = ("Nitrate_as_NO3_Mean", "Nitrate_as_NO3_Min", "Nitrate_as_NO3_Max")
VALIDATED_COLUMNS = {
    **{parameter: (column, *PARAMETER_RANGE_COLUMN_MAP[parameter])
       for parameter, column in PARAMETER_COLUMN_MAP.items()},
    "nitrate_as_no3": NITRATE_AS_NO3_COLUMNS,
}
RECORD_COLUMNS = [
    "Year", "State", "Monitoring_Location", "Station_Code", "station_key", "water_source",
    *(column for columns in VALIDATED_COLUMNS.values() for column in columns),
]

def _normalize_text(value: str | None) -> str:
    if value is None:
        return ""
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def _tokenize(value: str | None) -> list[str]:
    normalized = _normalize_text(value)
    return [token for token in normalized.split() if len(token) > 1]


def _safe_float(value: Any) -> float | None:
    if value is None or pd.isna(value):
        return None
    return round(float(value), 4)


def _format_station_code(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""

    try:
        return str(int(float(value)))
    except (TypeError, ValueError):
        return str(value).strip()


_RE_START_JUNK = re.compile(r"^[^a-zA-Z0-9]+")
_RE_END_JUNK = re.compile(r"[^a-zA-Z0-9]+$")
_RE_MULTI_SPACE = re.compile(r"[\s]{2,}")
_RE_MULTI_DASH = re.compile(r"-{2,}")

def _clean_location_name(value: Any, state_name: str = "") -> str:
    """Removes redundant dashes, repeated state names, and cleans up spacing."""
    if value is None or pd.isna(value):
        return ""

    text = str(value).strip()
    # Aggressively remove leading/trailing non-alphanumeric junk
    text = _RE_START_JUNK.sub("", text)
    text = _RE_END_JUNK.sub("", text)

    if state_name:
        upper_state = state_name.upper().strip()
        if upper_state:
            # Remove "DELHI DELHI" pattern
            text = text.replace(f"{upper_state} {upper_state}", upper_state)
            
            # Fast removal of state name at the end
            if text.upper().endswith(upper_state):
                text = text[:-len(upper_state)].strip(" ,-")

    # Final cleanup of multiple spaces/dashes
    text = _RE_MULTI_SPACE.sub(" ", text)
    text = _RE_MULTI_DASH.sub("-", text)
    return text.strip()


def _score_station_name(query: str, station_name: str, station_code: str | None = None) -> float:
    normalized_query = _normalize_text(query)
    normalized_station = _normalize_text(station_name)

    if not normalized_query or not normalized_station:
        return 0.0

    if station_code and normalized_query == _normalize_text(station_code):
        return 1.0

    if normalized_query == normalized_station:
        return 0.98

    if normalized_query in normalized_station or normalized_station in normalized_query:
        return 0.92

    query_tokens = set(_tokenize(query))
    station_tokens = set(_tokenize(station_name))
    token_overlap = len(query_tokens & station_tokens) / max(1, len(query_tokens))
    text_ratio = SequenceMatcher(None, normalized_query, normalized_station).ratio()

    score = float(max(text_ratio * 0.8 + token_overlap * 0.4, token_overlap * 0.9))
    return float(f"{score:.4f}")


def _dataset_paths() -> list[Path]:
    return sorted(DATA_PATH.glob(DATA_GLOB))


def validated_water_values(values, parameter: str):
    numeric = pd.to_numeric(values, errors="coerce")
    minimum, maximum = {"ph": (0, 14), "temperature": (-5, 100)}.get(parameter, (0, np.inf))
    return numeric.where(np.isfinite(numeric) & (numeric >= minimum) & (numeric <= maximum))


def validated_water_triplet(frame: pd.DataFrame, columns: tuple, parameter: str) -> tuple[pd.DataFrame, int]:
    observations = frame.reindex(columns=columns).apply(validated_water_values, parameter=parameter)
    if len(columns) != 3:
        return observations, 0
    average, low, high = (observations[column] for column in columns)
    reversed_range = low > high
    centers_outside_range = (average < low - 1e-6) | (average > high + 1e-6)
    observations.loc[reversed_range, [columns[1], columns[2]]] = np.nan
    observations.loc[centers_outside_range & ~reversed_range, columns[0]] = np.nan
    return observations, int((reversed_range | centers_outside_range).sum())


def _station_preview(station: dict, *, include_distance: bool = True) -> dict:
    payload = {
        "id": station["id"],
        "code": station.get("code"),
        "name": station["name"],
        "sample_count": station["sample_count"],
        "latest_year": station.get("latest_year"),
        "years": station["years"],
    }
    if include_distance:
        payload["distance_km"] = station.get("distance_km")
        if station.get("coordinate_source"):
            payload["coordinate_source"] = station["coordinate_source"]
    return payload


@lru_cache(maxsize=1)
def get_dataset_years() -> list[int]:
    frame = get_water_dataframe()
    if frame.empty:
        return []
    return sorted(int(year) for year in frame["Year"].dropna().astype(int).unique().tolist())


_index_lock = Lock()


def get_water_dataframe() -> pd.DataFrame:
    with _index_lock:
        return _cached_water_dataframe()


@lru_cache(maxsize=1)
def _cached_water_dataframe() -> pd.DataFrame:
    if CPCB_INDEX_PATH.is_file():
        from pyarrow.parquet import ParquetFile

        with ParquetFile(CPCB_INDEX_PATH) as source:
            return source.read(columns=RECORD_COLUMNS, use_threads=False).to_pandas(use_threads=False)
    records, _ = rebuild_cpcb_records()
    return records


def quarantine_shifted_columns(frame: pd.DataFrame) -> dict[str, int]:
    year = frame["Year"]
    tds = frame["TDS_Mean"]
    conductivity = frame["Conductivity_Mean"]
    shifted_2019 = year.eq(2019) & conductivity.between(4, 11) & (
        frame["BOD_Mean"].gt(14) | tds.le(10)
    )
    shifted_2020 = year.eq(2020) & frame["Fluoride_Mean"].gt(14) & (tds.isna() | tds.le(100))
    shifted_recent = (
        year.isin([2021, 2024]) & frame["Temp_Mean"].between(4, 11)
        & frame["pH_Mean"].isna() & frame["Total_Coliform_Mean"].gt(10)
        & (tds.le(10) | conductivity.le(5))
    )
    counts = {}
    for reason, mask, fields in (
        ("ph_in_conductivity_suspected", shifted_2019, set(VALIDATED_COLUMNS) - {"temperature"}),
        ("tds_in_fluoride_suspected", shifted_2020, {"tds", "fluoride", "arsenic"}),
        ("ph_in_temperature_suspected", shifted_recent, set(VALIDATED_COLUMNS)),
        ("low_tds_inconsistent_with_ec", year.isin([2021, 2024]) & tds.le(10)
         & (conductivity.gt(100) | (conductivity.isna() & frame["Total_Coliform_Mean"].gt(100))),
         {"tds", "fluoride", "arsenic"}),
    ):
        if mask.any():
            columns = [column for field in fields for column in VALIDATED_COLUMNS[field]]
            frame.loc[mask.fillna(False), columns] = np.nan
            counts[reason] = int(mask.sum())
    return counts


def rebuild_cpcb_records() -> tuple[pd.DataFrame, dict]:
    frames: list[pd.DataFrame] = []
    audit = {}

    for path in _dataset_paths():
        year_match = re.search(r"(\d{4})", path.stem)
        fallback_year = int(year_match.group(1)) if year_match else None

        required = {"Year", "State", "Monitoring_Location", "STN_Code", "water_source",
                    *(column for columns in VALIDATED_COLUMNS.values() for column in columns)}
        frame = pd.read_csv(path, dtype="string", usecols=lambda name: name in required)
        if "Year" not in frame.columns and fallback_year is not None:
            frame["Year"] = fallback_year

        frame["Year"] = pd.to_numeric(frame["Year"], errors="coerce")
        yearly = audit[str(fallback_year)] = {"source": path.name, "rows": len(frame), "parameters": {}}
        for parameter, columns in VALIDATED_COLUMNS.items():
            original = frame.reindex(columns=columns)
            readings, inconsistent = validated_water_triplet(original, columns, parameter)
            censored = original.apply(lambda values: values.astype("string").str.match(r"^\s*[<>≤≥]").fillna(False))
            invalid = original.notna() & ~censored & readings.isna()
            yearly["parameters"][parameter] = {
                "quarantined": int(invalid.to_numpy().sum()), "censored": int(censored.to_numpy().sum()),
                "inconsistent_ranges": inconsistent,
            }
            frame[list(columns)] = readings

        yearly["suspected_shift_rows"] = quarantine_shifted_columns(frame)
        frame["State"] = frame.get("State", "").fillna("").astype(str).str.strip()
        
        # Vectorized list comprehension is 100x faster than frame.apply(axis=1)
        locations = frame.get("Monitoring_Location", pd.Series("", index=frame.index))
        states = frame["State"]
        frame["Monitoring_Location"] = [
            _clean_location_name(loc, st) for loc, st in zip(locations, states)
        ]
        frame["Station_Code"] = frame.get("STN_Code", pd.Series("", index=frame.index)).map(_format_station_code)
        alipur_2018 = frame["Year"].eq(2018) & frame["State"].str.casefold().eq("delhi") & frame["Station_Code"].eq("3477")
        if alipur_2018.any():
            frame.loc[alipur_2018, ["pH_Min", "pH_Max", "pH_Mean"]] = 7.8
            frame.loc[alipur_2018, ["Conductivity_Min", "Conductivity_Max", "Conductivity_Mean"]] = 2870
            yearly["documented_correction"] = {"station": "3477", "source": "https://cpcb.nic.in/wqm/2018/NWMP_DATA_2018.pdf#page=12"}

        frame["station_key"] = frame["Station_Code"]
        missing_keys = frame["station_key"].eq("")
        frame.loc[missing_keys, "station_key"] = frame.loc[missing_keys, "Monitoring_Location"].map(
            _normalize_text
        )
        still_missing = frame["station_key"].eq("")
        frame.loc[still_missing, "station_key"] = (
            "station-" + frame.loc[still_missing].index.astype(str)
        )

        missing_location = frame["Monitoring_Location"].eq("")
        frame.loc[missing_location, "Monitoring_Location"] = frame.loc[missing_location, "Station_Code"].map(
            lambda value: f"Station {value}" if value else "Unknown monitoring location"
        )

        frames.append(frame)

    if not frames:
        return pd.DataFrame(columns=RECORD_COLUMNS), audit

    water = pd.concat(frames, ignore_index=True)
    water = water[water["State"].str.len() > 0].copy()
    water["Year"] = water["Year"].astype("Int64")
    water = water.drop_duplicates(
        subset=["Year", "State", "station_key", "Monitoring_Location"],
        keep="last",
    )
    water = water.reindex(columns=RECORD_COLUMNS)
    return water.reset_index(drop=True), audit


@lru_cache(maxsize=1)
def _state_lookup() -> dict[str, str]:
    frame = get_water_dataframe()
    states = sorted(str(state).strip() for state in frame["State"].dropna().unique().tolist())
    return {_normalize_text(state): state for state in states}


@lru_cache(maxsize=1)
def get_state_catalog() -> list[dict]:
    frame = get_water_dataframe()
    if frame.empty:
        return []

    states: list[dict] = []
    for state, group in frame.groupby("State"):
        years = sorted(int(year) for year in group["Year"].dropna().astype(int).unique().tolist())
        states.append(
            {
                "name": state,
                "sample_count": int(len(group)),
                "station_count": int(group["station_key"].nunique()),
                "years": years,
            }
        )

    return sorted(states, key=lambda item: item["name"].lower())


def get_available_states() -> list[str]:
    return [state["name"] for state in get_state_catalog()]


def resolve_state_name(place: str | None, formatted_address: str | None = None) -> str | None:
    state_lookup = _state_lookup()

    for text in (formatted_address, place):
        extracted = extract_state_from_text(text)
        if extracted:
            return extracted

    if place:
        normalized_place = _normalize_text(place)
        if normalized_place in state_lookup:
            return state_lookup[normalized_place]

        if place:
            mapped_state = CITY_TO_STATE.get(place.strip().lower())
            if mapped_state:
                return mapped_state

        close_match = get_close_matches(normalized_place, list(state_lookup.keys()), n=1, cutoff=0.75)
        if close_match:
            return state_lookup[close_match[0]]

    return None


from collections import defaultdict

@lru_cache(maxsize=1)
def _station_catalog_by_state() -> dict[str, list[dict]]:
    frame = get_water_dataframe()
    if frame.empty:
        return {}

    catalog: dict[str, list[dict]] = {}
    
    # 1. Fast vectorized extraction of the best Monitoring_Location name per station_key
    loc_stats = frame[["Year", "State", "station_key", "Monitoring_Location"]].dropna(
        subset=["Year", "Monitoring_Location"]
    ).copy()
    loc_stats["Monitoring_Location"] = loc_stats["Monitoring_Location"].astype(str).str.strip()
    loc_stats = loc_stats.groupby(["State", "station_key", "Monitoring_Location"]).agg(
        latest_year=("Year", "max"),
        frequency=("Year", "count"),
    ).reset_index()
    
    loc_stats["length"] = loc_stats["Monitoring_Location"].str.len()
    loc_stats = loc_stats.sort_values(
        by=["State", "station_key", "latest_year", "frequency", "length", "Monitoring_Location"],
        ascending=[True, True, False, False, False, True]
    )
    
    best_names = loc_stats.drop_duplicates(subset=["State", "station_key"], keep="first")
    best_name_map = best_names.set_index(["State", "station_key"])["Monitoring_Location"].to_dict()

    # 2. Fast iteration to collect years, samples, and codes
    station_data = defaultdict(lambda: defaultdict(lambda: {
        "years": set(),
        "sample_count": 0,
        "code": None
    }))

    for row in frame.itertuples(index=False):
        st = row.State
        key = row.station_key
        d = station_data[st][key]
        
        if pd.notna(row.Year):
            d["years"].add(int(row.Year))
        d["sample_count"] += 1
        
        if d["code"] is None and pd.notna(row.Station_Code) and row.Station_Code != "" and row.Station_Code != "nan":
            d["code"] = str(row.Station_Code)

    # 3. Assemble catalog output
    for state, stations in station_data.items():
        items = []
        for key, d in stations.items():
            years = sorted(list(d["years"]))
            name = best_name_map.get((state, key))
            if not name:
                name = d["code"] if d["code"] else "Unknown"
            
            items.append({
                "id": key,
                "code": d["code"],
                "name": str(name).strip(),
                "sample_count": d["sample_count"],
                "latest_year": years[-1] if years else None,
                "years": years
            })
        
        catalog[state] = sorted(items, key=lambda item: item["name"].lower())

    return catalog


def get_station_options(state: str) -> list[dict]:
    resolved_state = resolve_state_name(state)
    if not resolved_state:
        return []

    stations = _station_catalog_by_state().get(resolved_state, [])
    return [_station_preview(station, include_distance=False) for station in stations]


def get_stations_for_state(state: str) -> list[str]:
    return [station["name"] for station in get_station_options(state)]


def _rank_stations(state: str, queries: list[str], limit: int = 12) -> list[dict]:
    catalog = _station_catalog_by_state().get(state, [])
    if not catalog:
        return []

    ranked: list[tuple[float, dict]] = []
    for station in catalog:
        best_score = max(
            (_score_station_name(query, station["name"], station.get("code")) for query in queries if query),
            default=0.0,
        )
        if best_score <= 0:
            continue
        ranked.append((best_score, station))

    def _get_sort_key(item: Any) -> tuple[float, str]:
        score, station = item
        name = str(station.get("name", "")).lower()
        return (-float(score), name)

    ranked.sort(key=_get_sort_key)
    return [station for _, station in ranked[:limit]]


def resolve_station(state: str, station_id: str | None = None, location: str | None = None) -> tuple[dict | None, list[dict]]:
    resolved_state = resolve_state_name(state)
    if not resolved_state:
        return None, []

    catalog = _station_catalog_by_state().get(resolved_state, [])
    if not catalog:
        return None, []

    if station_id:
        for station in catalog:
            if station["id"] == station_id or (station.get("code") and station["code"] == station_id):
                return station, [station]

    if not location:
        return None, []

    normalized_query = _normalize_text(location)
    for station in catalog:
        if normalized_query == _normalize_text(station["name"]):
            return station, [station]
        if station.get("code") and normalized_query == _normalize_text(station["code"]):
            return station, [station]

    ranked = _rank_stations(resolved_state, [location], limit=5)
    if not ranked:
        return None, []

    best_station = ranked[0]
    best_score = _score_station_name(location, best_station["name"], best_station.get("code"))
    if best_score >= 0.42:
        return best_station, ranked

    return None, ranked


def _build_selection_payload(
    *,
    state: str,
    frame: pd.DataFrame,
    scope: str,
    matched_station: dict | None = None,
    nearby_stations: list[dict] | None = None,
    matched_location: str | None = None,
    distance_km: float | None = None,
    resolved_place: dict | None = None,
) -> dict:
    return {
        "state": state,
        "frame": frame.copy(),
        "scope": scope,
        "matched_station": matched_station,
        "nearby_stations": nearby_stations or [],
        "matched_location": matched_location,
        "distance_km": round(distance_km, 2) if distance_km is not None else None,
        "resolved_place": resolved_place,
    }


def select_records(state: str, station_id: str | None = None, location: str | None = None) -> dict | None:
    resolved_state = resolve_state_name(state)
    if not resolved_state:
        return None

    frame = get_water_dataframe()
    state_frame = frame[frame["State"] == resolved_state].copy()
    if state_frame.empty:
        return None

    if not station_id and not location:
        default_stations = [
            _station_preview(station, include_distance=False)
            for station in _station_catalog_by_state().get(resolved_state, [])[:5]
        ]
        return _build_selection_payload(
            state=resolved_state,
            frame=state_frame,
            scope="state",
            nearby_stations=default_stations,
        )

    matched_station, ranked = resolve_station(resolved_state, station_id=station_id, location=location)
    if matched_station:
        station_frame = state_frame[state_frame["station_key"] == matched_station["id"]].copy()
        nearby = [_station_preview(matched_station, include_distance=False)]
        return _build_selection_payload(
            state=resolved_state,
            frame=station_frame,
            scope="station",
            matched_station=matched_station,
            matched_location=matched_station["name"],
            nearby_stations=nearby,
        )

    return _build_selection_payload(
        state=resolved_state,
        frame=state_frame,
        scope="state",
        nearby_stations=[_station_preview(station, include_distance=False) for station in ranked],
    )


@lru_cache(maxsize=1)
def _load_station_coordinates(modified_ns: int) -> pd.DataFrame:
    from pyarrow.parquet import ParquetFile

    with ParquetFile(STATIONS_PATH) as source:
        return source.read(use_threads=False).to_pandas(use_threads=False)


def select_records_by_coordinates(lat: float, lon: float) -> dict | None:
    try:
        coordinates = _load_station_coordinates(STATIONS_PATH.stat().st_mtime_ns)
    except (OSError, ValueError, ImportError):
        return None

    catalogs = {
        state: {station["id"]: station for station in stations}
        for state, stations in _station_catalog_by_state().items()
    }
    candidates = []
    for row in coordinates.itertuples(index=False):
        station = catalogs.get(row.state, {}).get(row.station_id)
        if station is None or not (-90 <= row.latitude <= 90 and -180 <= row.longitude <= 180):
            continue
        distance = haversine_km(lat, lon, row.latitude, row.longitude)
        candidates.append((distance, row.coordinate_source != "cpcb_station", row, station))
    if not candidates:
        return None

    candidates.sort(key=lambda item: (item[1], item[0], item[2].station_id))
    distance, approximate, selected, station = candidates[0]
    nearby = []
    seen = set()
    for km, approximate_candidate, row, candidate in candidates:
        if row.state != selected.state or row.station_id in seen:
            continue
        nearby.append(_station_preview({
            **candidate, "distance_km": None if approximate_candidate else round(km, 2),
            "coordinate_source": row.coordinate_source,
        }))
        seen.add(row.station_id)
        if len(nearby) == 3:
            break

    frame = get_water_dataframe()
    station_frame = frame[(frame["State"] == selected.state) & (frame["station_key"] == selected.station_id)]
    if station_frame.empty:
        return None

    return _build_selection_payload(
        state=selected.state,
        frame=station_frame,
        scope="nearby",
        matched_station={**station, "coordinate_source": selected.coordinate_source},
        nearby_stations=nearby,
        matched_location=station["name"],
        distance_km=None if approximate else distance,
        resolved_place={
            "city": None if pd.isna(selected.city) else str(selected.city),
            "formatted_address": f"{station['name']}, {selected.state}",
            "state": selected.state,
            "coordinate_source": selected.coordinate_source,
        },
    )


def get_all_records() -> list[dict]:
    frame = get_water_dataframe()
    if frame.empty:
        return []

    records: list[dict] = []
    for row in frame.itertuples(index=False):
        records.append(
            {
                "year": int(row.Year),
                "state": str(row.State),
                "location": str(row.Monitoring_Location),
                "station_id": str(row.station_key),
                "station_code": str(row.Station_Code) if row.Station_Code else None,
                **{
                    parameter: _safe_float(getattr(row, column))
                    for parameter, column in PARAMETER_COLUMN_MAP.items()
                },
            }
        )
    return records


def get_state_data(place: str, formatted_address: str | None = None) -> list[dict]:
    state = resolve_state_name(place, formatted_address)
    if not state:
        return []

    frame = get_water_dataframe()
    state_frame = frame[frame["State"] == state]
    if state_frame.empty:
        return []

    records: list[dict] = []
    for row in state_frame.itertuples(index=False):
        records.append(
            {
                "year": int(row.Year),
                "state": state,
                "location": str(row.Monitoring_Location),
                "ph": _safe_float(getattr(row, "pH_Mean", None)),
                "tds": _safe_float(getattr(row, "TDS_Mean", None)),
            }
        )

    return records


def analyze_trend(records: list[dict] | None) -> dict | None:
    if not records:
        return None

    ph_values = [record["ph"] for record in records if record.get("ph") is not None]
    tds_values = [record["tds"] for record in records if record.get("tds") is not None]
    tds_by_year: dict[int, list[float]] = {}

    for record in records:
        tds_value = record.get("tds")
        if tds_value is None:
            continue
        tds_by_year.setdefault(int(record["year"]), []).append(float(tds_value))

    years = sorted(tds_by_year)
    avg_tds = round(mean(tds_values), 2) if tds_values else None
    avg_ph = round(mean(ph_values), 2) if ph_values else None
    latest_year = years[-1] if years else None
    latest_tds = round(mean(tds_by_year[latest_year]), 2) if latest_year else None

    trend = "unknown"
    if len(years) >= 2:
        first_tds = mean(tds_by_year[years[0]])
        last_tds = mean(tds_by_year[years[-1]])
        delta = last_tds - first_tds
        if abs(delta) <= 50:
            trend = "stable"
        elif delta > 0:
            trend = "worsening"
        else:
            trend = "improving"
    elif latest_tds is not None:
        trend = "stable"

    status = "unknown"
    advisory = "Groundwater history is limited for this state."

    if latest_tds is not None or avg_ph is not None:
        tds_status = "unknown"
        if latest_tds is not None:
            if latest_tds <= 500:
                tds_status = "good"
            elif latest_tds <= 2000:
                tds_status = "caution"
            else:
                tds_status = "unsafe"

        ph_status = "unknown"
        if avg_ph is not None:
            ph_status = "good" if 6.5 <= avg_ph <= 8.5 else "caution"

        if "unsafe" in {tds_status, ph_status}:
            status = "unsafe"
        elif "caution" in {tds_status, ph_status}:
            status = "caution"
        else:
            status = "good"

        if status == "good":
            advisory = "Historical groundwater signals are broadly normal, but treated water is still safer for drinking."
        elif status == "caution":
            advisory = "Groundwater quality shows caution-level signals. Prefer filtered or tested water before drinking."
        else:
            advisory = "Groundwater quality looks poor in the historical dataset. Avoid untreated drinking use."

    return {
        "state": records[0]["state"],
        "sample_count": len(records),
        "year_count": len(years),
        "years": years,
        "avg_tds": avg_tds,
        "latest_tds": latest_tds,
        "avg_ph": avg_ph,
        "latest_year": latest_year,
        "trend": trend,
        "status": status,
        "advisory": advisory,
    }
