from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
import struct
import subprocess
import time
import zipfile

import httpx
import numpy as np
import pandas as pd
from PIL import Image
from sklearn.neighbors import BallTree

Image.MAX_IMAGE_PIXELS = None

REPO = Path(r"c:\Projects\LifeCheckAi")
DATA = REPO / "lifecheckai" / "backend" / "data"
SCRATCH = Path(r"C:\Users\PIYUSH\.gemini\antigravity\brain\7109bb31-b448-436c-92aa-b42c19761b6f\scratch")
GEO_DIR = SCRATCH / "geophys"
GEO_DIR.mkdir(parents=True, exist_ok=True)
OUT_PATH = SCRATCH / "geophys_features_20127_wells.parquet"

EARTH_RADIUS_KM = 6371.0088
IGH_R = 6378137.0

SOILGRIDS_LAYERS = {
    "soil_ph_top": ("phh2o", "phh2o_0-5cm_mean_5000.tif", 10.0),
    "soil_ph_sub": ("phh2o", "phh2o_15-30cm_mean_5000.tif", 10.0),
    "soil_clay_g_kg": ("clay", "clay_15-30cm_mean_5000.tif", 1.0),
    "soil_sand_g_kg": ("sand", "sand_15-30cm_mean_5000.tif", 1.0),
    "soil_silt_g_kg": ("silt", "silt_15-30cm_mean_5000.tif", 1.0),
    "soil_soc_dg_kg": ("soc", "soc_0-5cm_mean_5000.tif", 1.0),
    "soil_cec_mmol_kg": ("cec", "cec_15-30cm_mean_5000.tif", 1.0),
    "soil_bdod_cg_cm3": ("bdod", "bdod_15-30cm_mean_5000.tif", 1.0),
    "soil_nitrogen_cg_kg": ("nitrogen", "nitrogen_0-5cm_mean_5000.tif", 1.0),
}


def extract_coast_distance(lats: np.ndarray, lons: np.ndarray) -> np.ndarray:
    ne_zip = GEO_DIR / "ne_10m_coastline.zip"
    if not ne_zip.exists() or ne_zip.stat().st_size < 1_000_000:
        subprocess.run([
            "curl.exe", "-4", "-k", "-sL", "--max-time", "90", "-A", "Mozilla/5.0",
            "-o", str(ne_zip),
            "https://naciscdn.org/naturalearth/10m/physical/ne_10m_coastline.zip",
        ], check=True)

    # Pure Python ESRI Shapefile PolyLine reader (zero GDAL/pyshp dependency)
    pts: list[tuple[float, float]] = []
    with zipfile.ZipFile(ne_zip) as zf:
        shp_name = next(n for n in zf.namelist() if n.endswith(".shp"))
        raw = zf.read(shp_name)
    pos = 100  # skip 100-byte main file header
    total = len(raw)
    while pos + 8 <= total:
        _, content_words = struct.unpack(">ii", raw[pos:pos + 8])
        pos += 8
        rec_end = pos + content_words * 2
        if rec_end > total:
            break
        shape_type = struct.unpack("<i", raw[pos:pos + 4])[0]
        if shape_type == 3:  # PolyLine
            xmin, ymin, xmax, ymax, num_parts, num_points = struct.unpack("<ddddii", raw[pos + 4:pos + 44])
            # Keep only India/Indian Ocean bounding region for fast BallTree
            if xmax >= 62.0 and xmin <= 102.0 and ymax >= 2.0 and ymin <= 38.0:
                pts_offset = pos + 44 + 4 * num_parts
                coords = np.frombuffer(raw[pts_offset:pts_offset + 16 * num_points], dtype="<f8").reshape(-1, 2)
                mask = (coords[:, 0] >= 62.0) & (coords[:, 0] <= 102.0) & (coords[:, 1] >= 2.0) & (coords[:, 1] <= 38.0)
                if mask.any():
                    sub = coords[mask]
                    pts.append(np.column_stack([sub[:, 1], sub[:, 0]]))  # (lat, lon)
        pos = rec_end

    coast_pts = np.vstack(pts)
    tree = BallTree(np.radians(coast_pts), metric="haversine")
    dist_rad, _ = tree.query(np.radians(np.column_stack([lats, lons])), k=1)
    coast_km = (dist_rad[:, 0] * EARTH_RADIUS_KM).astype(np.float32)
    print(f"Coastline distance: {len(coast_pts):,} India vertices | min={coast_km.min():.1f} med={np.median(coast_km):.1f} max={coast_km.max():.1f} km", flush=True)
    return coast_km


def download_and_sample_soilgrids(lats: np.ndarray, lons: np.ndarray) -> dict[str, np.ndarray]:
    def _dl(item):
        col, (prop, fname, scale) = item
        dest = GEO_DIR / fname
        if not dest.exists() or dest.stat().st_size < 1_000_000:
            url = f"https://files.isric.org/soilgrids/latest/data_aggregated/5000m/{prop}/{fname}"
            subprocess.run(["curl.exe", "-4", "-k", "-sL", "--max-time", "90", "-A", "Mozilla/5.0", "-o", str(dest), url], check=True)
        return col, dest, scale

    downloaded = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for col, dest, scale in pool.map(_dl, SOILGRIDS_LAYERS.items()):
            downloaded[col] = (dest, scale)

    phi = np.deg2rad(lats)
    lam = np.deg2rad(lons)
    lam0 = np.deg2rad(30.0)
    x = IGH_R * lam0 + IGH_R * (lam - lam0) * np.cos(phi)
    y = IGH_R * phi

    out: dict[str, np.ndarray] = {}
    for col, (dest, scale) in downloaded.items():
        with Image.open(dest) as im:
            arr = np.array(im, dtype=np.int32)
            px_x, px_y, _ = im.tag_v2[33550]
            _, _, _, x0_ul, y0_ul, _ = im.tag_v2[33922]
        h, w = arr.shape
        cols_i = np.clip(np.round((x - x0_ul) / px_x).astype(int), 0, w - 1)
        rows_i = np.clip(np.round((y0_ul - y) / px_y).astype(int), 0, h - 1)
        vals = arr[rows_i, cols_i].astype(np.float64)
        missing = vals <= 0
        # For masked urban/coastal pixels, take median of nearest valid pixels in expanding 3x3 -> 7x7 -> 15x15 window
        for idx in np.where(missing)[0]:
            r, c = rows_i[idx], cols_i[idx]
            found = np.nan
            for rad in (2, 4, 8):
                patch = arr[max(0, r - rad):min(h, r + rad + 1), max(0, c - rad):min(w, c + rad + 1)]
                valid = patch[patch > 0]
                if len(valid):
                    found = float(np.median(valid))
                    break
            vals[idx] = found
        vals = np.where(vals > 0, vals / scale, np.nan).astype(np.float32)
        out[col] = vals
        print(f"SoilGrids {col:20s}: coverage={np.isfinite(vals).mean():.2%} | med={np.nanmedian(vals):.2f}", flush=True)
    return out


def _sample_epsg4326_tif(tif_bytes: bytes, lats: np.ndarray, lons: np.ndarray) -> tuple[np.ndarray, np.ndarray, tuple]:
    import io
    with Image.open(io.BytesIO(tif_bytes)) as im:
        arr = np.array(im, dtype=np.float32)
        px_x, px_y, _ = im.tag_v2[33550]
        _, _, _, x0_ul, y0_ul, _ = im.tag_v2[33922]
    h, w = arr.shape
    cols_i = np.clip(np.floor((lons - x0_ul) / px_x).astype(int), 0, w - 1)
    rows_i = np.clip(np.floor((y0_ul - lats) / px_y).astype(int), 0, h - 1)
    vals = arr[rows_i, cols_i].copy()
    # WorldClim nodata is very negative (e.g., -3.4e38 or -32768)
    bad = (~np.isfinite(vals)) | (vals < -1000.0)
    vals[bad] = np.nan
    for idx in np.where(bad)[0]:
        r, c = rows_i[idx], cols_i[idx]
        for rad in (1, 2, 4):
            patch = arr[max(0, r - rad):min(h, r + rad + 1), max(0, c - rad):min(w, c + rad + 1)]
            ok = patch[np.isfinite(patch) & (patch >= -1000.0)]
            if len(ok):
                vals[idx] = float(np.median(ok))
                break
    return vals.astype(np.float32), arr, (rows_i, cols_i, h, w, px_x, px_y)


def download_and_sample_worldclim(lats: np.ndarray, lons: np.ndarray) -> dict[str, np.ndarray]:
    elev_zip = GEO_DIR / "wc2.1_5m_elev.zip"
    bio_zip = GEO_DIR / "wc2.1_10m_bio.zip"
    for dest, url in [
        (elev_zip, "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_5m_elev.zip"),
        (bio_zip, "https://geodata.ucdavis.edu/climate/worldclim/2_1/base/wc2.1_10m_bio.zip"),
    ]:
        if not dest.exists() or dest.stat().st_size < 1_000_000:
            print(f"Downloading {dest.name}...", flush=True)
            subprocess.run(["curl.exe", "-4", "-k", "-sL", "--max-time", "120", "-A", "Mozilla/5.0", "-o", str(dest), url], check=True)

    out: dict[str, np.ndarray] = {}
    with zipfile.ZipFile(elev_zip) as zf:
        tif_name = next(n for n in zf.namelist() if n.endswith(".tif"))
        elev, arr, (rows_i, cols_i, h, w, px_x, px_y) = _sample_epsg4326_tif(zf.read(tif_name), lats, lons)
    out["elevation_m"] = elev
    # Compute 3x3 (~27 km) local relief & slope from neighboring elevation pixels directly!
    relief = np.zeros(len(lats), dtype=np.float32)
    slope = np.zeros(len(lats), dtype=np.float32)
    cell_km = float(px_y) * 111.32
    for idx in range(len(lats)):
        r, c = rows_i[idx], cols_i[idx]
        patch = arr[max(0, r - 1):min(h, r + 2), max(0, c - 1):min(w, c + 2)]
        ok = patch[np.isfinite(patch) & (patch >= -1000.0)]
        if len(ok) >= 2 and np.isfinite(elev[idx]):
            relief[idx] = float(np.max(ok) - np.min(ok))
            slope[idx] = float(np.mean(np.abs(ok - elev[idx])) / max(cell_km, 1.0))
    out["terrain_relief_25km_m"] = relief
    out["local_slope_m_per_km"] = slope
    print(f"WorldClim 5m Elev: coverage={np.isfinite(elev).mean():.2%} | med={np.nanmedian(elev):.0f}m | med_relief={np.nanmedian(relief):.0f}m", flush=True)

    bio_targets = {
        "bio_1.tif": "bio01_mean_temp_c",
        "bio_4.tif": "bio04_temp_seasonality",
        "bio_5.tif": "bio05_max_temp_warmest_c",
        "bio_12.tif": "bio12_annual_precip_mm",
        "bio_15.tif": "bio15_precip_seasonality",
        "bio_18.tif": "bio18_warmest_qtr_precip_mm",
    }
    with zipfile.ZipFile(bio_zip) as zf:
        names = zf.namelist()
        for suffix, col in bio_targets.items():
            match = next((n for n in names if n.endswith("_" + suffix) or n.endswith(suffix)), None)
            if match is None:
                continue
            vals, _, _ = _sample_epsg4326_tif(zf.read(match), lats, lons)
            out[col] = vals
            print(f"WorldClim {col:28s}: coverage={np.isfinite(vals).mean():.2%} | med={np.nanmedian(vals):.2f}", flush=True)

    # Classic De Martonne Aridity Index = Annual Precip / (Mean Temp + 10)
    if "bio12_annual_precip_mm" in out and "bio01_mean_temp_c" in out:
        out["aridity_demartonne"] = (
            out["bio12_annual_precip_mm"] / np.maximum(out["bio01_mean_temp_c"] + 10.0, 1.0)
        ).astype(np.float32)
        print(f"De Martonne Aridity Index          : med={np.nanmedian(out['aridity_demartonne']):.2f}", flush=True)
    return out


def main():
    wells = pd.read_parquet(DATA / "borewell_latest_index.parquet", columns=["station_key", "lat", "lon", "state_key", "district_key"])
    lats = wells["lat"].to_numpy(dtype=float)
    lons = wells["lon"].to_numpy(dtype=float)
    print(f"Extracting Phase 3 geophysical features for {len(wells):,} CGWB borewells...", flush=True)

    feat = pd.DataFrame({"station_key": wells["station_key"].astype(str)})
    feat["coast_distance_km"] = extract_coast_distance(lats, lons)
    feat["is_coastal_50km"] = (feat["coast_distance_km"] <= 50.0).astype(np.int8)

    soil = download_and_sample_soilgrids(lats, lons)
    for k, v in soil.items():
        feat[k] = v

    wc = download_and_sample_worldclim(lats, lons)
    for k, v in wc.items():
        feat[k] = v

    # Also compute exact IMD 2009-2021 climatological normal per well (strictly pre-holdout)
    imd_path = DATA / "raw" / "imd_rainfall" / "imd_rf25_annual_grid_2009_2025.parquet"
    imd = pd.read_parquet(imd_path)
    cells = imd[["grid_lat", "grid_lon"]].drop_duplicates().reset_index(drop=True)
    cells["cell_id"] = np.arange(len(cells), dtype=np.int32)
    imd = imd.merge(cells, on=["grid_lat", "grid_lon"], how="left")
    clim = imd[imd["year"] <= 2021].groupby("cell_id", as_index=False).agg(
        imd_clim_annual_rain_mm=("annual_rain_mm", "mean"),
        imd_clim_monsoon_rain_mm=("monsoon_jjas_rain_mm", "mean"),
    )
    tree = BallTree(np.radians(cells[["grid_lat", "grid_lon"]].to_numpy(dtype=float)), metric="haversine")
    _, cidx = tree.query(np.radians(np.column_stack([lats, lons])), k=1)
    matched = clim.set_index("cell_id").reindex(cells["cell_id"].to_numpy()[cidx[:, 0]]).reset_index(drop=True)
    feat["imd_clim_annual_rain_mm"] = matched["imd_clim_annual_rain_mm"].astype(np.float32)
    feat["imd_clim_monsoon_rain_mm"] = matched["imd_clim_monsoon_rain_mm"].astype(np.float32)
    if "bio01_mean_temp_c" in feat:
        feat["imd_aridity_demartonne"] = (
            feat["imd_clim_annual_rain_mm"] / np.maximum(feat["bio01_mean_temp_c"] + 10.0, 1.0)
        ).astype(np.float32)

    # Join IN-GRES 2025 district extraction context (for transparency & ablation)
    ingres = pd.read_parquet(DATA / "ingres_district_extraction.parquet")
    ing_map = ingres.drop_duplicates(["state_key", "district_key"]).set_index(["state_key", "district_key"])
    keys = pd.MultiIndex.from_arrays([wells["state_key"].astype(str), wells["district_key"].astype(str)])
    ing_hit = ing_map.reindex(keys).reset_index(drop=True)
    # Fallback: state median extraction when district spelling differs
    state_med = ingres.groupby("state_key")["stage_of_extraction_pct"].median()
    feat["ingres_stage_of_extraction_pct"] = ing_hit["stage_of_extraction_pct"].fillna(
        wells["state_key"].astype(str).map(state_med)
    ).astype(np.float32)
    feat["ingres_stressed_units_pct"] = ing_hit["stressed_units_pct"].astype(np.float32)
    print(f"IN-GRES exact district match: {ing_hit['stage_of_extraction_pct'].notna().mean():.2%} | with state fallback: {feat['ingres_stage_of_extraction_pct'].notna().mean():.2%}", flush=True)

    feat.to_parquet(OUT_PATH, index=False, compression="zstd")
    print(f"\nSaved {OUT_PATH.name}: {feat.shape[0]:,} wells x {feat.shape[1]} cols ({OUT_PATH.stat().st_size:,} bytes)", flush=True)


if __name__ == "__main__":
    main()
