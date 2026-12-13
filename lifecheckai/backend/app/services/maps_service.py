from __future__ import annotations

import asyncio
import re
import unicodedata
from bisect import bisect_left
from collections import defaultdict
from difflib import get_close_matches, SequenceMatcher
from functools import lru_cache
from pathlib import Path

import httpx

from ..config import GOOGLE_MAPS_API_KEY
from ..utils.ttl_cache import TTLCache

GOOGLE_URL = "https://maps.googleapis.com/maps/api/geocode/json"
OPEN_METEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
INDEX = Path(__file__).resolve().parents[2] / "data" / "borewell_latest_index.parquet"
PIN_INDEX = INDEX.with_name("india_post_pin_index.parquet")
COORDINATE_PAIR = re.compile(r"([+-]?(?:\d+(?:\.\d*)?|\.\d+))\s*,\s*([+-]?(?:\d+(?:\.\d*)?|\.\d+))")
PIN = re.compile(r"[1-9][0-9]{5}")
PIN_PREFIX = re.compile(r"[1-9][0-9]{1,5}")
CAPITALS = {
    "Delhi": ("Delhi", "New Delhi", 28.6139, 77.2090),
    "Mumbai": ("Maharashtra", "Mumbai City", 19.0760, 72.8777),
    "Bengaluru": ("Karnataka", "Bengaluru Urban", 12.9716, 77.5946),
    "Chennai": ("Tamil Nadu", "Chennai", 13.0827, 80.2707),
    "Kolkata": ("West Bengal", "Kolkata", 22.5726, 88.3639),
    "Hyderabad": ("Telangana", "Hyderabad", 17.3850, 78.4867),
    "Jaipur": ("Rajasthan", "Jaipur", 26.9124, 75.7873),
    "Guwahati": ("Assam", "Kamrup Metropolitan", 26.1445, 91.7362),
    "Leh": ("Ladakh", "Leh", 34.1667, 77.5833),
    "Kohima": ("Nagaland", "Kohima", 25.6751, 94.1086),
    "Shimla": ("Himachal Pradesh", "Shimla", 31.1048, 77.1734),
}
ALIASES = {
    "new delhi": "Delhi", "bangalore": "Bengaluru", "bombay": "Mumbai",
    "madras": "Chennai", "calcutta": "Kolkata", "gauhati": "Guwahati",
    "cochin": "Kochi",
}
_resolved = TTLCache(1024, 3600)
_provider_cache = TTLCache(1024, 3600)
_suggestion_tasks = {}


def coordinates_in_scope(lat: float, lon: float) -> bool:
    return 6 <= lat <= 38 and 68 <= lon <= 98


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    cleaned = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w]+", " ", cleaned).split())


def _query_parts(query: str) -> tuple[str, str]:
    name, _, area = query.partition(",")
    name = normalize(name).removesuffix(" district")
    area = normalize(area.split(",", 1)[0])
    return normalize(ALIASES.get(name, name)), "" if area in {"india", "in"} else area


def _payload(city: str, state: str | None, district: str | None, lat: float, lon: float,
             source: str, match: str, address: str | None = None) -> dict:
    address = address or ", ".join(dict.fromkeys(filter(None, (city, district, state, "India"))))
    return {
        "city": city, "display_name": address, "formatted_address": address,
        "state": state, "district": district, "lat": lat, "lon": lon, "resolution_source": source,
        "geocoding": {"provider": source, "source": source, "match": match, "state": state, "district": district},
    }


def _direct_coordinates(query: str) -> dict | None:
    pair = COORDINATE_PAIR.fullmatch(query)
    if not pair:
        return None
    lat, lon = map(float, pair.groups())
    return get_place_from_coordinates(lat, lon)


def get_place_from_coordinates(lat: float, lon: float) -> dict | None:
    if not coordinates_in_scope(lat, lon):
        return None
    return _payload("Selected coordinates", None, None, lat, lon, "coordinate_input", "precise", f"{lat:.6f}, {lon:.6f}")


@lru_cache(maxsize=1)
def warm_postcodes() -> tuple[dict, list[str]]:
    from pyarrow.parquet import ParquetFile

    with ParquetFile(PIN_INDEX) as source:
        by_pin = {row["pin"]: row for row in source.read().to_pylist()}
    return by_pin, sorted(by_pin)


def _pin_matches(query: str, limit: int) -> list[dict]:
    try:
        rows, codes = warm_postcodes()
    except (OSError, ValueError):
        return []
    start = bisect_left(codes, query)
    places = []
    for code in codes[start:start + limit]:
        if not code.startswith(query):
            break
        row = rows[code]
        office = row["office"] or f"PIN {code}"
        division = row["division"] if row["division"] != office else None
        label = ", ".join(filter(None, (f"{code} · {office}", division, "India")))
        place = _payload(office, None, None, row["lat"], row["lon"], "india_post", "postal_area", label)
        places.append({**place, "postal_code": code})
    return places


@lru_cache(maxsize=1)
def warm_gazetteer() -> tuple[dict[str, list[dict]], list[str]]:
    from pyarrow.parquet import ParquetFile

    rows = defaultdict(list)
    groups = defaultdict(list)
    with ParquetFile(INDEX) as source:
        fields = ["state", "district", "station", "lat", "lon"]
        fields.extend(name for name in ("block", "village") if name in source.schema_arrow.names)
        for row in source.read(columns=fields).to_pylist():
            state, district = row["state"], row["district"]
            lat, lon = row["lat"], row["lon"]
            if not state or lat is None or lon is None or not coordinates_in_scope(lat, lon):
                continue
            for name in ("state", "district", "block", "village"):
                if label := row.get(name):
                    groups[(name, label.strip(), state, None if name == "state" else district)].append((lat, lon))
            station = re.sub(r"(?:\s+Q|[-\s]+PZ)$", "", (row["station"] or "").strip(" *"), flags=re.I)
            if station:
                groups[("monitoring_site", station, state, district)].append((lat, lon))

    for (kind, label, state, district), points in groups.items():
        latitudes, longitudes = zip(*points)
        city = label.title() if label.isupper() else label
        district = district.title() if district and district.isupper() else district
        place = _payload(city, state, district, sum(latitudes) / len(points), sum(longitudes) / len(points),
                         "cgwb_gazetteer", kind)
        rows[normalize(label)].append(place)
    for city, (state, district, lat, lon) in CAPITALS.items():
        rows[normalize(city)].insert(0, _payload(city, state, district, lat, lon, "offline_capital", "city_center"))
    for alias, canonical in ALIASES.items():
        if normalize(canonical) in rows:
            rows[alias] = rows[normalize(canonical)]
    return dict(rows), sorted(rows)


def _local_matches(query: str, autocomplete: bool = False) -> list[dict]:
    term, area = _query_parts(query)
    if len(term) < 2 or PIN.fullmatch(term):
        return []
    try:
        rows, names = warm_gazetteer()
    except (OSError, ValueError):
        return []
    matches = [term] if term in rows else []
    if autocomplete:
        start = bisect_left(names, term)
        end = bisect_left(names, term + chr(0x10ffff))
        matches.extend(name for name in names[start:min(end, start + 24)] if name != term)
    if not matches and len(term) >= 5:
        matches = get_close_matches(term, names, n=4, cutoff=0.82)
    places = [
        row for name in matches
        for row in sorted(rows[name], key=lambda row: row["geocoding"]["match"] not in {"district", "city_center"})
        if not area or area in {normalize(row[key] or "") for key in ("state", "district")}
    ]
    if autocomplete and term not in rows:
        places.sort(key=lambda row: row["geocoding"]["match"] not in {"district", "city_center"})
    return places


def public_city_center(city: str) -> dict | None:
    term, _ = _query_parts(city)
    for row in _local_matches(city):
        if normalize(row["city"]) == term:
            return row
    return None


async def _request(client: httpx.AsyncClient, url: str, params: dict) -> dict | None:
    try:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        return data if isinstance(data, dict) else None
    except (httpx.HTTPError, ValueError):
        return None


def _relevant(candidate: str, term: str, autocomplete: bool) -> bool:
    name = normalize(candidate)
    return name == term or (
        bool(name) and (
            (autocomplete and name.startswith(term)) or
            (len(term) >= 5 and SequenceMatcher(None, term, name).ratio() >= 0.82)
        )
    )


async def _google(client: httpx.AsyncClient, query: str, autocomplete: bool) -> list[dict] | None:
    if not GOOGLE_MAPS_API_KEY or GOOGLE_MAPS_API_KEY == "dummy":
        return []
    data = await _request(client, GOOGLE_URL, {"address": query, "key": GOOGLE_MAPS_API_KEY,
                                               "region": "in", "components": "country:IN"})
    if not data or data.get("status") not in {"OK", "ZERO_RESULTS"}:
        return None
    term, _ = _query_parts(query)
    results = []
    for row in data.get("results") or []:
        if not autocomplete and row.get("partial_match"):
            continue
        components = {kind: field for field in row.get("address_components", []) for kind in field.get("types", [])}
        if components.get("country", {}).get("short_name") != "IN":
            continue
        def component(kind: str) -> str | None:
            return components.get(kind, {}).get("long_name")
        state, district = component("administrative_area_level_1"), component("administrative_area_level_2")
        if PIN.fullmatch(term):
            if component("postal_code") != term:
                continue
        elif not any(_relevant(field.get("long_name", ""), term, autocomplete)
                     for key, field in components.items() if key not in {"country", "political"}):
            continue
        address = row.get("formatted_address") or query
        city = component("locality") or component("postal_town") or address.split(",")[0]
        location = row.get("geometry", {}).get("location", {})
        lat, lon = location.get("lat"), location.get("lng")
        if isinstance(lat, (int, float)) and isinstance(lon, (int, float)) and coordinates_in_scope(lat, lon):
            results.append(_payload(city, state, district, lat, lon, "google", "geocoded", address))
    return results


async def _open_meteo(client: httpx.AsyncClient, query: str, autocomplete: bool) -> list[dict] | None:
    data = await _request(client, OPEN_METEO_URL, {
        "name": query, "count": 10, "language": "en", "format": "json", "countryCode": "IN",
    })
    if data is None:
        return None
    term, _ = _query_parts(query)
    ranked = []
    for row in data.get("results") or []:
        city, lat, lon = row.get("name"), row.get("latitude"), row.get("longitude")
        if (row.get("country_code") != "IN" or not isinstance(city, str)
                or not isinstance(lat, (int, float)) or not isinstance(lon, (int, float))
                or not coordinates_in_scope(lat, lon)):
            continue
        if not PIN.fullmatch(term) and not _relevant(city, term, autocomplete):
            continue
        ranked.append((normalize(city) == term, row.get("population") or 0, _payload(
            city, row.get("admin1"), row.get("admin2"), lat, lon, "open_meteo",
            "postal_code" if PIN.fullmatch(term) else "geocoded",
        )))
    return [entry[2] for entry in sorted(ranked, key=lambda entry: entry[:2], reverse=True)]


def _valid_query(query: str) -> bool:
    return bool(PIN.fullmatch(query) or (
        any(char.isalpha() for char in query)
        and not (query.isalnum() and any(char.isdecimal() for char in query))
    ))


async def _lookup(client, provider, query, autocomplete):
    key = (provider.__name__, query.casefold(), autocomplete)
    if (cached := _provider_cache.get(key)) is not None:
        return cached
    try:
        rows = await asyncio.wait_for(provider(client, query, autocomplete), timeout=3.0)
    except TimeoutError:
        return []
    if rows is not None:
        _provider_cache.put(key, rows)
    return rows or []


async def resolve_location(city: str) -> dict | None:
    query = " ".join(city.split())
    if COORDINATE_PAIR.fullmatch(query):
        return _direct_coordinates(query)
    if not _valid_query(query):
        return None
    key = query.casefold()
    if (cached := _resolved.get(key)) is not None:
        return cached
    alias, _, qualifier = query.partition(",")
    provider_query = ALIASES.get(normalize(alias), alias) + (f",{qualifier}" if qualifier else "")
    async with httpx.AsyncClient(timeout=3.0) as client:
        rows = await _lookup(client, _google, provider_query, False)
        if not rows:
            rows = await _lookup(client, _open_meteo, provider_query, False)
    if not rows:
        rows = _pin_matches(query, 1) if PIN.fullmatch(query) else _local_matches(query)
    if rows:
        if PIN.fullmatch(query):
            rows[0] = {**rows[0], "postal_code": query}
        _resolved.put(key, rows[0])
        return rows[0]
    return None


def get_coordinates(city: str) -> dict | None:
    return asyncio.run(resolve_location(city))


async def _remote_suggestions(query: str) -> list[dict]:
    async with await asyncio.to_thread(httpx.AsyncClient, timeout=3.0) as client:
        sources = await asyncio.gather(*(_lookup(client, provider, query, True) for provider in (_google, _open_meteo)))
    return [row for source in sources for row in source]


async def suggest_locations(query: str, limit: int = 8) -> list[dict]:
    query = " ".join(query.split())
    if COORDINATE_PAIR.fullmatch(query):
        direct = _direct_coordinates(query)
        return [direct] if direct else []
    if PIN_PREFIX.fullmatch(query):
        local = _pin_matches(query, limit)
        if len(query) < 6:
            return local
    elif _valid_query(query):
        local = _local_matches(query, autocomplete=True)
    else:
        return []

    cached_sources = [_provider_cache.get((provider.__name__, query.casefold(), True))
                      for provider in (_google, _open_meteo)]
    remote = [row for source in cached_sources if source is not None for row in source]
    task_key = (asyncio.get_running_loop(), query.casefold())
    task = _suggestion_tasks.get(task_key)
    if task is None and None in cached_sources and len(_suggestion_tasks) < 32:
        task = asyncio.create_task(_remote_suggestions(query))
        _suggestion_tasks[task_key] = task
        task.add_done_callback(lambda _: _suggestion_tasks.pop(task_key, None))
    if task is not None:
        ready, _ = await asyncio.wait((task,), timeout=0.10 if local else 3.0)
        if ready:
            remote = task.result()
    result = []
    seen = set()
    for row in (*remote, *local):
        district = normalize(row["district"] or "").removesuffix(" district")
        signature = (normalize(row["city"]), normalize(row["state"] or ""), district)
        if PIN.fullmatch(query):
            signature = query
            row = {**row, "postal_code": query}
        if signature not in seen:
            seen.add(signature)
            result.append(row)
        if len(result) == limit:
            break
    return result
