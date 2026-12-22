import re
from collections import defaultdict
from pathlib import Path
from uuid import uuid4

import geopandas as gpd
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from sklearn.neighbors import BallTree


DATA = Path(__file__).resolve().parents[1] / "data"
RAW = DATA / "raw"
PROJECTED_CRS = "EPSG:7755"
EARTH_RADIUS_KM = 6371.0088

IDENTITY = {
    "station": ("station", "station name", "monitoring location", "location"),
    "state": ("state", "state name"),
    "district": ("district", "district name"),
    "lat": ("latitude", "lat"),
    "lon": ("longitude", "lon", "lng", "long"),
    "sample_date": ("data acquisition time", "sample date", "date", "sampling date"),
}
CHEMICAL = {
    "ph": ("ph", "ph value", "potential of hydrogen"),
    "ec": ("electric conductivity", "electrical conductivity", "specific electrical conductivity", "ec", "conductivity"),
    "tds": ("total dissolved solids", "total dissolved solid", "tds"),
    "alkalinity": ("total alkalinity", "alkalinity"),
    "chloride": ("chloride", "chlorides", "cl"),
    "nitrate": ("nitrate", "nitrate n", "nitrate as no3", "nitrate as n", "no3"),
    "sulphate": ("sulphate", "sulfate", "so4"),
    "fluoride": ("fluoride", "f"),
    "hardness": ("total hardness", "hardness", "total hardness as caco3"),
    "calcium": ("calcium", "ca"),
    "magnesium": ("magnesium", "mg"),
    "iron": ("iron", "fe"),
    "arsenic": ("arsenic", "as"),
    "uranium_raw_ug_l": ("uranium", "u"),
    "manganese": ("manganese", "mn"),
}
PHYSICAL = {
    "temperature_c": ("temperature", "water temperature", "temperature water"),
    "turbidity_ntu": ("turbidity",),
}
GROUNDWATER_LEVEL = {"gwl": ("groundwater level quarterly manual", "ground water level quarterly manual")}
RAIN = {
    "state": IDENTITY["state"],
    "district": IDENTITY["district"],
    "sample_date": ("date", "rainfall date"),
    "cumulative_actual_mm": ("cumulative actual", "cumulative acutual", "cumulative actual mm", "cumulative acutual mm"),
    "cumulative_normal_mm": ("cumulative normal", "cumulative normal mm"),
    "rainfall_departure_pct": (
        "cumulative departure per", "cumulative departue per", "cumulative departure percent",
        "cumulative departure", "cumulative departure percentage",
    ),
}
STATE_ALIASES = {
    "andamannicobarislands": "andamanandnicobarislands",
    "delhincr": "delhi",
    "jammukashmir": "jammuandkashmir",
    "nctofdelhi": "delhi",
    "newdelhi": "delhi",
    "orissa": "odisha",
    "pondicherry": "puducherry",
    "uttaranchal": "uttarakhand",
}
DISTRICT_ALIASES = {
    ("delhi", "newdelhi"): "newdelhi",
    ("karnataka", "bangaloreurban"): "bengaluruurban",
    ("karnataka", "bangalorerural"): "bengalururural",
    ("kerala", "trivandrum"): "thiruvananthapuram",
    ("odisha", "khordha"): "khurda",
    ("tamilnadu", "tiruchirapalli"): "tiruchirappalli",
    ("westbengal", "barddhaman"): "bardhaman",
}
METRICS = ("latest_gwl_m", "mean_gwl_m", "gwl_obs_count", "gwl_depletion_slope_m_per_yr")
STATION_POINT = ["station_key", "lat", "lon"]
PARAMETERS = [*CHEMICAL, *PHYSICAL]
CHEMICAL_RANGES = {
    "ph": (3, 12),
    "ec": (0, 100_000),
    "tds": (0, 100_000),
    "hardness": (0, 25_000),
    "chloride": (0, 50_000),
    "sulphate": (0, 25_000),
    "alkalinity": (0, 10_000),
    "calcium": (0, 10_000),
    "magnesium": (0, 10_000),
    "iron": (0, 100),
    "arsenic": (0, 10),
    "uranium_raw_ug_l": (0, 5_000),
}
HISTORICAL_LEVEL_FIELDS = ["latest_gwl_m", "gwl_depletion_slope_m_per_yr"]
RAIN_FIELDS = ["cumulative_actual_mm", "cumulative_normal_mm", "rainfall_departure_pct"]


def compact(value):
    return re.sub(r"[^a-z0-9]", "", value.casefold())


def header_key(value):
    return compact(re.sub(r"[(\[].*?[)\]]", "", value.replace("\r", " ").replace("\n", " ")))


def read_source(path):
    try:
        return pd.read_csv(path, dtype=str, encoding="utf-8-sig")
    except UnicodeDecodeError:
        return pd.read_csv(path, dtype=str, encoding="cp1252")


def extract(frame, names, required, source):
    columns = defaultdict(list)
    for raw in frame.columns:
        columns[header_key(raw)].append(raw)
    result = {}
    headers = {}
    for name, aliases in names.items():
        matches = list(dict.fromkeys(raw for alias in aliases for raw in columns[header_key(alias)]))
        if matches:
            values = frame[matches[0]]
            for other in matches[1:]:
                values = values.combine_first(frame[other])
            result[name] = values
            headers[name] = matches
        elif name in required:
            raise ValueError(f"{source}: missing {name!r}; available headers: {list(frame.columns)!r}")
        else:
            result[name] = pd.Series(pd.NA, index=frame.index, dtype="string")
    return pd.DataFrame(result), headers


def read_collection(directory, names, required):
    paths = sorted((RAW / directory).glob("*.csv"))
    if not paths:
        raise FileNotFoundError(f"No source files in {RAW / directory}")
    frames = []
    headers = defaultdict(set)
    for path in paths:
        frame, selected = extract(read_source(path), names, required, path.name)
        frames.append(frame)
        for name, fields in selected.items():
            headers[name].update(fields)
    absent = sorted(set(names) - set(headers))
    if absent:
        print(f"{directory} columns absent across all files: {', '.join(absent)}")
    return pd.concat(frames, ignore_index=True), headers


def date_value(values):
    values = values.astype("string").str.strip()
    parsed = pd.to_datetime(values, format="%d-%m-%Y %H:%M", errors="coerce")
    return parsed.fillna(pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")).dt.normalize()


def rainfall_date(values):
    values = values.astype("string").str.strip()
    parsed = pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")
    return parsed.fillna(pd.to_datetime(values, format="mixed", dayfirst=True, errors="coerce")).dt.normalize()


def number(values):
    return pd.to_numeric(values, errors="coerce").replace([np.inf, -np.inf], np.nan)


def key_values(values):
    return values.astype("string").str.casefold().str.replace(r"[^a-z0-9]", "", regex=True)


def region_keys(frame, state="state", district="district"):
    states = key_values(frame[state]).replace(STATE_ALIASES)
    districts = key_values(frame[district])
    aliases = pd.Series(
        (DISTRICT_ALIASES.get((s, d), d) for s, d in zip(states, districts)),
        index=frame.index, dtype="string",
    )
    return states, aliases


def station_rows(frame, require_coordinates=True):
    frame = frame.copy()
    for field in ("station", "state", "district"):
        frame[field] = frame[field].astype("string").str.strip()
    frame["sample_date"] = date_value(frame["sample_date"])
    frame["state_key"], frame["district_key"] = region_keys(frame)
    frame["station_name_key"] = key_values(frame["station"])
    valid = frame["sample_date"].notna()
    for field in ("station_name_key", "state_key", "district_key"):
        valid &= frame[field].notna() & frame[field].ne("")
    if require_coordinates:
        frame["lat"], frame["lon"] = number(frame["lat"]), number(frame["lon"])
        valid &= frame["lat"].between(6, 38) & frame["lon"].between(68, 98)
    frame = frame.loc[valid].copy()
    frame["station_key"] = frame["state_key"].str.cat(
        [frame["district_key"], frame["station_name_key"]], sep="|",
    )
    return frame


def clean_chemistry():
    required = {*IDENTITY, "ph", "nitrate", "uranium_raw_ug_l"}
    raw, headers = read_collection("cgwb_chemical", IDENTITY | CHEMICAL, required)
    raw_count = len(raw)
    clean = station_rows(raw)
    clean = clean.loc[clean["sample_date"].dt.year.ge(2010)].copy()
    if clean.empty:
        raise ValueError("No valid CGWB chemical samples from 2010 onward")
    for param in CHEMICAL:
        values = number(clean[param])
        bounds = CHEMICAL_RANGES.get(param)
        valid = values.ge(0) if bounds is None else values.between(
            *bounds, inclusive="right" if param in {"ec", "tds"} else "both",
        )
        clean[param] = values.where(valid)
    clean["year"] = clean["sample_date"].dt.year.astype("int16")
    clean["month"] = clean["sample_date"].dt.month.astype("int8")
    for parameter in ("nitrate", "uranium_raw_ug_l"):
        print(f"Source {parameter} header(s): {', '.join(sorted(headers[parameter]))}")
    print("Uranium values are retained verbatim. The raw µg/L field name denotes an inferred scale, pending unit verification.")
    return clean, raw_count


def add_physical(panel):
    fields = {k: v for k, v in IDENTITY.items() if k not in {"lat", "lon"}}
    raw, _ = read_collection("cgwb_physical", fields | PHYSICAL, {*fields, *PHYSICAL})
    physical = station_rows(raw, require_coordinates=False)
    physical["temperature_c"] = number(physical["temperature_c"])
    turbidity = number(physical["turbidity_ntu"])
    physical["turbidity_ntu"] = turbidity.where(turbidity.ge(0))
    keys = ["station_key", "sample_date"]
    daily = physical.groupby(keys, as_index=False)[list(PHYSICAL)].median()
    return panel.merge(daily, on=keys, how="left", validate="many_to_one")


def daily_levels():
    raw, _ = read_collection("cgwb_levels", IDENTITY | GROUNDWATER_LEVEL, {*IDENTITY, "gwl"})
    clean = station_rows(raw)
    clean["gwl"] = number(clean["gwl"])
    clean = clean.loc[clean["sample_date"].dt.year.between(2021, 2025) & clean["gwl"].notna()]
    if clean.empty:
        raise ValueError("No valid quarterly CGWB level readings from 2021 through 2025")
    daily = clean.groupby(
        ["station_key", "state_key", "district_key", "sample_date"], as_index=False,
    )[["lat", "lon", "gwl"]].median().sort_values("sample_date")
    daily["time_years"] = (daily["sample_date"] - pd.Timestamp("2021-01-01")).dt.days / 365.25
    daily["time_squared"] = daily["time_years"] ** 2
    daily["time_level"] = daily["time_years"] * daily["gwl"]
    return daily


def level_summary(daily):
    summary = daily.groupby("station_key", as_index=False).agg(
        state_key=("state_key", "last"), district_key=("district_key", "last"),
        lat=("lat", "last"), lon=("lon", "last"),
        latest_gwl_m=("gwl", "last"), mean_gwl_m=("gwl", "mean"),
        gwl_obs_count=("gwl", "size"), first_date=("sample_date", "min"),
        last_date=("sample_date", "max"), time=("time_years", "mean"),
        time_squared=("time_squared", "mean"), time_level=("time_level", "mean"),
    )
    valid = summary["gwl_obs_count"].ge(3) & summary["last_date"].ge(
        summary["first_date"] + pd.DateOffset(years=1),
    )
    slope = (summary["time_level"] - summary["time"] * summary["mean_gwl_m"]) / (
        summary["time_squared"] - summary["time"] ** 2
    ).where(valid)
    summary["gwl_depletion_slope_m_per_yr"] = slope
    return summary


def add_levels(stations, wells):
    keys = ["state_key", "district_key"]
    district = wells.groupby(keys, as_index=False).agg(
        district_latest_gwl_m=("latest_gwl_m", "median"),
        district_gwl_slope_m_per_yr=("gwl_depletion_slope_m_per_yr", "median"),
    )
    stations = stations.merge(district, on=keys, how="left", validate="many_to_one")
    location = ["lat", "lon"]
    model = BallTree(np.radians(wells[location].to_numpy()), metric="haversine")
    distance, nearest = model.query(np.radians(stations[location].to_numpy()), k=1)
    distance_km = distance[:, 0] * EARTH_RADIUS_KM
    matched = distance_km <= 25
    neighbor = wells.iloc[nearest[:, 0]]
    for name in METRICS:
        stations[name] = np.where(matched, neighbor[name].to_numpy(dtype=float, na_value=np.nan), np.nan)
    stations["gwl_station_distance_km"] = np.where(matched, distance_km, np.nan)
    fallback = ~matched & stations["district_latest_gwl_m"].notna()
    stations.loc[fallback, "latest_gwl_m"] = stations.loc[fallback, "district_latest_gwl_m"]
    stations.loc[fallback, "gwl_depletion_slope_m_per_yr"] = stations.loc[fallback, "district_gwl_slope_m_per_yr"]
    stations["gwl_match_type"] = np.select(
        [matched, fallback], ["station_25km", "district_fallback"], default="missing",
    )
    return stations


def add_historical_levels(panel, daily):
    measured_years = daily["sample_date"].dt.year
    parts = []
    for year, rows in panel.groupby("year", sort=False):
        known = daily.loc[measured_years.lt(year)]
        if known.empty:
            continue
        points = rows[[*STATION_POINT, "state_key", "district_key"]].drop_duplicates(STATION_POINT)
        historical = add_levels(points, level_summary(known))
        historical = historical[[*STATION_POINT, *HISTORICAL_LEVEL_FIELDS]].copy()
        historical["year"] = year
        parts.append(historical)
    names = {field: f"prior_year_{field}" for field in HISTORICAL_LEVEL_FIELDS}
    if not parts:
        return panel.assign(**dict.fromkeys(names.values(), np.nan))
    return panel.merge(
        pd.concat(parts, ignore_index=True).rename(columns=names),
        on=[*STATION_POINT, "year"], how="left", validate="many_to_one",
    )


def read_polygons(path, fields):
    polygons = gpd.read_file(path, engine="pyogrio", columns=list(fields))
    bounds = polygons.total_bounds
    if polygons.empty or not np.isfinite(bounds).all() or max(abs(bounds)) < 100_000:
        raise ValueError(f"{path.name}: expected nonempty EPSG:7755 geometries in meters; bounds={bounds}")
    return polygons.set_crs(PROJECTED_CRS, allow_override=True).rename(columns=fields)


def choose_match(rows, by):
    return rows.sort_values(by, kind="stable").loc[lambda frame: ~frame.index.duplicated()]


def polygon_match(points, polygons):
    matched = gpd.sjoin(points, polygons, how="inner", predicate="within")
    matched = choose_match(matched, ["index_right"])
    missing = points.loc[~points.index.isin(matched.index)]
    nearest = gpd.sjoin_nearest(
        missing, polygons, how="inner", max_distance=5000, distance_col="polygon_distance_m",
    ) if not missing.empty else matched.iloc[:0].copy().assign(polygon_distance_m=np.nan)
    nearest = choose_match(nearest, ["polygon_distance_m", "index_right"])
    fields = polygons.columns.drop("geometry")
    result = pd.concat([matched[fields], nearest[fields]]).reindex(points.index)
    result["method"] = np.select(
        [points.index.isin(matched.index), points.index.isin(nearest.index)],
        ["within", "nearest_5km"], default="unmatched",
    )
    return result


def add_geography(stations):
    points = gpd.GeoDataFrame(
        geometry=gpd.points_from_xy(stations["lon"], stations["lat"]), crs="EPSG:4326",
    ).to_crs(PROJECTED_CRS)
    aquifer_path = RAW / "cgwb_aquifers" / "Major_Principal_Aquifer.geojson"
    aquifers = read_polygons(aquifer_path, {
        "pas_code": "aquifer_pas_code", "pas_name": "aquifer_pas_name",
        "mas_name": "aquifer_mas_name", "age": "aquifer_age",
    })
    aquifer_match = polygon_match(points, aquifers).rename(columns={"method": "aquifer_match_type"})
    district_path = RAW / "boundaries" / "district_nwic.GeoJSON"
    districts = read_polygons(district_path, {"state_name": "nwic_state", "district": "nwic_district"})
    district_match = polygon_match(points, districts).rename(columns={"method": "district_match_type"})
    return stations.join(aquifer_match).join(district_match)


def add_rainfall(stations):
    grid_path = RAW / "imd_rainfall" / "imd_rf25_annual_grid_2009_2025.parquet"
    if grid_path.is_file():
        grid = pd.read_parquet(grid_path)
        cells = grid[["grid_lat", "grid_lon"]].drop_duplicates().reset_index(drop=True)
        cells["cell_id"] = np.arange(len(cells), dtype=np.int32)
        grid = grid.merge(cells, on=["grid_lat", "grid_lon"], how="left")
        latest_year = int(grid["year"].max())
        clim = (
            grid.loc[grid["year"].lt(latest_year)]
            .groupby("cell_id", as_index=False)["annual_rain_mm"]
            .mean()
            .rename(columns={"annual_rain_mm": "cumulative_normal_mm"})
        )
        latest = (
            grid.loc[grid["year"].eq(latest_year), ["cell_id", "annual_rain_mm", "monsoon_jjas_rain_mm"]]
            .rename(columns={"annual_rain_mm": "cumulative_actual_mm"})
            .merge(clim, on="cell_id", how="left")
        )
        latest["rainfall_departure_pct"] = (
            100.0 * (latest["cumulative_actual_mm"] - latest["cumulative_normal_mm"])
            / np.maximum(latest["cumulative_normal_mm"], 1.0)
        ).astype("float32")
        latest["imd_date"] = pd.Timestamp(f"{latest_year}-12-31")
        tree = BallTree(np.radians(cells[["grid_lat", "grid_lon"]].to_numpy(dtype=float)), metric="haversine")
        _, idx = tree.query(np.radians(stations[["lat", "lon"]].to_numpy(dtype=float)), k=1)
        matched = latest.set_index("cell_id").reindex(cells["cell_id"].to_numpy()[idx[:, 0]]).reset_index(drop=True)
        matched.index = stations.index
        print(f"IMD 0.25° gridded rainfall matched: {matched['imd_date'].notna().mean():.2%} (as of {latest_year}-12-31)")
        return stations.join(matched[["imd_date", *RAIN_FIELDS]])

    path = RAW / "imd_rainfall" / "rainfall_districtwise_daily_imd.csv"
    rain, _ = extract(read_source(path), RAIN, set(RAIN), path.name)
    rain["imd_date"] = rainfall_date(rain["sample_date"])
    low, high = rain["imd_date"].min(), rain["imd_date"].max()
    if pd.isna(low):
        raise ValueError("No valid dates in IMD district rainfall")
    print(f"IMD date range: {low.date()} to {high.date()}")
    for name in RAIN_FIELDS:
        rain[name] = number(rain[name].astype("string").str.replace(r"[% ,]", "", regex=True))
    rain["rain_state"], rain["rain_district"] = region_keys(rain)
    rain = rain.loc[rain["imd_date"].notna() & rain["rain_state"].ne("") & rain["rain_district"].ne("")]
    keys = ["rain_state", "rain_district"]
    latest = rain.dropna(subset=RAIN_FIELDS, how="all").sort_values("imd_date", kind="stable")
    latest = latest.drop_duplicates(keys, keep="last").set_index(keys)[["imd_date", *RAIN_FIELDS]]
    raw_keys = pd.MultiIndex.from_frame(stations[["state_key", "district_key"]], names=keys)
    nwic_state, nwic_district = region_keys(stations, state="nwic_state", district="nwic_district")
    nwic_keys = pd.MultiIndex.from_arrays([nwic_state, nwic_district], names=keys)
    direct = latest.reindex(raw_keys).set_axis(stations.index)
    spatial = latest.reindex(nwic_keys).set_axis(stations.index)
    use_spatial = direct["imd_date"].isna()
    matches = pd.concat([direct.loc[~use_spatial], spatial.loc[use_spatial]])
    return stations.join(matches)


def latest_index(panel):
    station = "station_key"
    ordered = panel.sort_values("sample_date", kind="stable")
    latest = ordered.drop_duplicates(station, keep="last").set_index(station)
    latest = latest.drop(columns=PARAMETERS).rename(columns={"sample_date": "latest_sample_date"})
    latest["obs_years"] = ordered.groupby(station)["year"].nunique()
    for param in PARAMETERS:
        measured = ordered[[station, "year", param]].dropna(subset=[param])
        annual = measured.drop_duplicates([station, "year"], keep="last")
        current = annual.drop_duplicates(station, keep="last").set_index(station)
        previous_key = pd.MultiIndex.from_arrays([current.index, current["year"] - 3], names=[station, "year"])
        previous = annual.set_index([station, "year"])[param].reindex(previous_key).to_numpy(
            dtype=float, na_value=np.nan,
        )
        latest[param] = current[param]
        latest[f"{param}_trend_3yr_delta"] = current[param] - previous
    return latest.reset_index()


def river_index():
    path = RAW / "cpcb_river" / "gee_stations_2024.csv"
    river = read_source(path)
    international = {
        "bod": ("bod", "b o d", "biochemical oxygen demand", "b o d 3 days 27 c",
                "b o d 3 days 27°c", "bod 3 days 27 c"),
        "do": ("do", "d o", "dissolved oxygen"),
        "fecal_coliform": ("fecal coliform", "faecal coliform"),
        "total_coliform": ("total coliform",),
        "station_code": ("station code", "station id", "code"),
    }
    names = IDENTITY | CHEMICAL | PHYSICAL | international
    known = {header_key(alias): name for name, aliases in names.items() for alias in aliases}
    numeric = {*CHEMICAL, *PHYSICAL, "lat", "lon", "bod", "do", "fecal_coliform", "total_coliform", "year"}
    result = pd.DataFrame(index=river.index)
    for header in river:
        name = known.get(header_key(header), re.sub(r"[^a-z0-9]+", "_", header.strip().casefold()).strip("_"))
        value = river[header]
        base, _, statistic = name.rpartition("_")
        range_value = statistic in {"min", "max", "mean", "median", "avg"} and known.get(header_key(base)) in numeric
        if name in numeric or range_value or re.search(r"mg\s*/\s*l|mpn\s*/\s*100|µg\s*/\s*l", header, re.I):
            value = number(value)
        result[name] = result[name].combine_first(value) if name in result else value
    result["year"] = np.int16(2024)
    result["water_source"] = "cpcb_river"
    return result


def report(panel, latest, raw_count):
    print("\nCGWB groundwater audit")
    in_period = panel.loc[panel["year"].between(2018, 2025)]
    print(f"Raw chemical rows: {raw_count:,} | Cleaned (2010+): {len(panel):,} | Cleaned (2018+): {panel['year'].ge(2018).sum():,}")
    print(f"Unique stations: {len(latest):,} | States: {latest['state_key'].nunique()} | Dates: "
          f"{panel['sample_date'].min().date()} to {panel['sample_date'].max().date()}")
    groups = {
        "aquifer_match_type": ("within", "nearest_5km", "unmatched"),
        "gwl_match_type": ("station_25km", "district_fallback", "missing"),
    }
    for name, categories in groups.items():
        rates = latest[name].value_counts(normalize=True)
        print(f"{name}: " + " | ".join(f"{category} {rates.get(category, 0):.2%}" for category in categories))
    print(f"IMD rainfall match: {latest['imd_date'].notna().mean():.2%}")
    print("\nParameter | Non-Null Count | % Non-Null (2018-2025) | Min | p50 | p95 | p99 | Max")
    print("-" * 88)
    for param in PARAMETERS:
        series = panel[param].dropna()
        rate = in_period[param].notna().mean()
        values = [series.min(), *series.quantile([0.50, 0.95, 0.99]), series.max()] if not series.empty else [np.nan] * 5
        print(f"{param} | {len(series):,} | {rate:.2%} | " + " | ".join(f"{value:.7g}" for value in values))
    print("\n| Parameter | Min | p50 | p99 | Max |")
    print("|---|---:|---:|---:|---:|")
    for param in CHEMICAL_RANGES:
        values = panel[param]
        limits = [values.min(), *values.quantile([0.5, 0.99]), values.max()]
        print(f"| {param} | " + " | ".join(f"{value:.7g}" for value in limits) + " |")


def write_parquet(frame, path, size_limit_mb=None):
    frame = frame.copy()
    for name in frame.select_dtypes(include="floating"):
        if name not in {"lat", "lon"}:
            frame[name] = frame[name].astype("float32")
    for name in frame.select_dtypes(include=["object", "string"]):
        if frame[name].nunique() <= len(frame) // 2:
            frame[name] = frame[name].astype("category")
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        pq.write_table(pa.Table.from_pandas(frame, preserve_index=False), temporary, compression="zstd")
        size = temporary.stat().st_size
        if size_limit_mb is not None and size >= size_limit_mb * 1_000_000:
            raise ValueError(f"{path.name} is {size:,} bytes; expected under {size_limit_mb} MB")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(f"{path.name}: {size / 1_000_000:.6f} MB ({size:,} bytes)")


def main():
    panel, raw_count = clean_chemistry()
    panel = add_physical(panel)
    stations = panel[[*STATION_POINT, "state_key", "district_key"]].drop_duplicates(STATION_POINT).reset_index(drop=True)
    stations = add_geography(stations)
    daily = daily_levels()
    stations = add_levels(stations, level_summary(daily))
    stations = add_rainfall(stations)
    spatial_fields = stations.drop(columns=["state_key", "district_key"])
    panel = panel.merge(spatial_fields, on=STATION_POINT, how="left", validate="many_to_one")
    panel = add_historical_levels(panel, daily)
    panel = panel.drop(columns="station_name_key")
    latest = latest_index(panel)
    river = river_index()
    report(panel, latest, raw_count)
    print()
    write_parquet(panel, DATA / "borewell_panel.parquet")
    write_parquet(latest, DATA / "borewell_latest_index.parquet", size_limit_mb=12)
    write_parquet(river, DATA / "cpcb_river_latest.parquet", size_limit_mb=1)


if __name__ == "__main__":
    main()
