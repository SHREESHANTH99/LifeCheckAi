from pathlib import Path
import sys

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from lifecheckai.backend.app.services.water_service import (
    DATA_PATH,
    STATIONS_PATH,
    _clean_location_name,
    _format_station_code,
    _normalize_text,
    get_water_dataframe,
)

STATE_CENTROIDS = {
    "andaman nicobar islands": (12.5, 92.8), "andhra pradesh": (15.9, 79.7),
    "arunachal pradesh": (28.2, 94.7), "assam": (26.1, 92.9), "bihar": (25.9, 85.7),
    "chandigarh": (30.73, 76.78), "chhattisgarh": (21.3, 82.0), "delhi": (28.65, 77.2),
    "dadra nagar haveli daman diu": (20.2, 73.0), "goa": (15.35, 74.1),
    "gujarat": (22.7, 71.6), "haryana": (29.0, 76.1), "himachal pradesh": (31.9, 77.3),
    "jammu kashmir": (33.6, 75.1), "jharkhand": (23.6, 85.3), "karnataka": (14.7, 76.0),
    "kerala": (10.4, 76.4), "ladakh": (34.2, 77.6), "lakshadweep": (10.55, 72.64),
    "madhya pradesh": (23.5, 78.5), "maharashtra": (19.5, 75.4), "manipur": (24.7, 93.9),
    "meghalaya": (25.5, 91.3), "mizoram": (23.2, 92.8), "nagaland": (26.1, 94.5),
    "odisha": (20.5, 84.4), "puducherry": (11.94, 79.81), "punjab": (31.0, 75.3),
    "rajasthan": (26.6, 73.9), "sikkim": (27.6, 88.5), "tamil nadu": (11.0, 78.4),
    "telangana": (17.9, 79.1), "tripura": (23.7, 91.7), "uttar pradesh": (26.9, 80.9),
    "uttarakhand": (30.1, 79.2), "west bengal": (23.2, 87.9),
}
STATE_ALIASES = {
    "nct of delhi": "delhi", "new delhi": "delhi", "orissa": "odisha",
    "pondicherry": "puducherry", "uttaranchal": "uttarakhand",
    "dadra nagar haveli": "dadra nagar haveli daman diu",
    "daman diu": "dadra nagar haveli daman diu",
}
CITY_CENTROIDS = {
    "andhra pradesh": {"vijayawada": (16.51, 80.65), "visakhapatnam": (17.69, 83.22), "tirupati": (13.63, 79.42)},
    "assam": {"guwahati": (26.14, 91.74)},
    "bihar": {"patna": (25.61, 85.14)},
    "gujarat": {"ahmedabad": (23.02, 72.57), "surat": (21.17, 72.83), "vadodara": (22.31, 73.18)},
    "haryana": {"gurugram": (28.46, 77.03), "gurgaon": (28.46, 77.03), "faridabad": (28.41, 77.31)},
    "jharkhand": {"ranchi": (23.34, 85.31), "jamshedpur": (22.80, 86.20)},
    "karnataka": {"bengaluru": (12.97, 77.59), "bangalore": (12.97, 77.59), "mysuru": (12.30, 76.64)},
    "kerala": {"kochi": (9.93, 76.27), "thiruvananthapuram": (8.52, 76.94), "kozhikode": (11.26, 75.78)},
    "madhya pradesh": {"bhopal": (23.26, 77.41), "indore": (22.72, 75.86)},
    "maharashtra": {"mumbai": (19.08, 72.88), "pune": (18.52, 73.86), "nagpur": (21.15, 79.09), "nashik": (20.0, 73.79)},
    "odisha": {"bhubaneswar": (20.30, 85.82), "cuttack": (20.46, 85.88)},
    "punjab": {"amritsar": (31.63, 74.87), "ludhiana": (30.90, 75.86)},
    "rajasthan": {"jaipur": (26.91, 75.79), "jodhpur": (26.24, 73.02)},
    "tamil nadu": {"chennai": (13.08, 80.27), "coimbatore": (11.02, 76.96), "madurai": (9.93, 78.12)},
    "telangana": {"hyderabad": (17.39, 78.49), "warangal": (17.97, 79.60)},
    "uttar pradesh": {"lucknow": (26.85, 80.95), "kanpur": (26.45, 80.33), "varanasi": (25.32, 82.97), "noida": (28.54, 77.39)},
    "uttarakhand": {"dehradun": (30.32, 78.03), "haridwar": (29.95, 78.16)},
    "west bengal": {"kolkata": (22.57, 88.36), "howrah": (22.59, 88.26), "siliguri": (26.73, 88.40)},
}
OUTPUT_COLUMNS = [
    "state", "station_id", "station_code", "monitoring_location", "latitude", "longitude", "coordinate_source", "city",
]


def _state_key(state: str) -> str:
    normalized = " ".join(token for token in _normalize_text(state).split() if token not in {"and", "of"})
    return STATE_ALIASES.get(normalized, normalized)


def _coordinate_indexes(paths: list[Path]) -> tuple[dict, dict]:
    codes = {}
    names = {}
    for path in paths:
        data = pd.read_csv(path, dtype="string")
        columns = {_normalize_text(column): column for column in data.columns}
        lat = columns.get("latitude") or columns.get("lat")
        lon = columns.get("longitude") or columns.get("lon") or columns.get("lng")
        state = columns.get("state")
        code = columns.get("station code") or columns.get("stn code")
        name = columns.get("location") or columns.get("monitoring location")
        if not lat or not lon or not state or not (code or name):
            continue

        for record in data.to_dict("records"):
            try:
                latitude, longitude = float(record[lat]), float(record[lon])
            except (TypeError, ValueError):
                continue
            if not (6 <= latitude <= 38 and 67 <= longitude <= 98) or pd.isna(record[state]):
                continue
            region = _state_key(record[state])
            location = _normalize_text(_clean_location_name(record.get(name), record[state]))
            station_code = _format_station_code(record.get(code))
            if station_code:
                codes[(region, station_code)] = (latitude, longitude)
            if location:
                names[(region, location)] = (latitude, longitude)
    return codes, names


def pregeocode_stations(output: Path = STATIONS_PATH) -> int:
    stations = get_water_dataframe()[["State", "station_key", "Station_Code", "Monitoring_Location"]].drop_duplicates()
    codes, names = _coordinate_indexes(sorted(DATA_PATH.glob("raw/cpcb_river/gee_stations_*.csv")))
    locations = []
    for state, station_id, station_code, location in stations.itertuples(index=False, name=None):
        region = _state_key(state)
        normalized_location = _normalize_text(location)
        coords = names.get((region, normalized_location)) or codes.get((region, station_code))
        city = None
        source = "cpcb_station"
        if coords is None:
            city_name = next(
                (city for city in CITY_CENTROIDS.get(region, {}) if f" {city} " in f" {normalized_location} "), None,
            )
            if city_name is not None:
                coords = CITY_CENTROIDS[region][city_name]
                city = city_name.title()
                source = "city_centroid"
            else:
                coords = STATE_CENTROIDS.get(region)
                source = "state_centroid"
        if coords is not None:
            locations.append((state, station_id, station_code, location, *coords, source, city))

    frame = pd.DataFrame(locations, columns=OUTPUT_COLUMNS)
    frame.to_parquet(output, index=False)
    print(frame["coordinate_source"].value_counts().to_string())
    return len(frame)


if __name__ == "__main__":
    print(f"Saved {pregeocode_stations()} station locations to {STATIONS_PATH.name}")
