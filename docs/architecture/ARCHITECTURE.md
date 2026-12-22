# LifeCheck AI — System, Data & ML Architecture

> **Scope & Verification Policy:** Every component, file path, dataset size, feature count, hyperparameter, and evaluation metric in this document is traced directly from the repository source code, checked-in Parquet metadata, JSON audit/metric manifests, and verification reports. Components are explicitly categorized as **Implemented & Verified**, **Planned / Unverified**, **Gated by Default**, or **Disabled / Removed**. Architectural rationales distinguish **(Documented)** decisions (explicitly stated in repo docs, code comments, or reports) from **(Inferred)** engineering decisions.

---

## Table of Contents

1. [Overall System Architecture](#1-overall-system-architecture)
2. [End-to-End Request Flow](#2-end-to-end-request-flow)
3. [Data Engineering Pipeline](#3-data-engineering-pipeline)
4. [ML Training Pipelines (3 Separate Models)](#4-ml-training-pipelines)
   - [4a. Domestic Borewell Suite (v2–v4)](#4a-domestic-borewell-suite-v2v4)
   - [4b. CPCB Chemical Deterioration Classifier (v6 Repaired)](#4b-cpcb-chemical-deterioration-classifier-v6-repaired)
   - [4c. Pan-India Hourly PM2.5 Bias Correction Regressor (v2)](#4c-pan-india-hourly-pm25-bias-correction-regressor-v2)
5. [ML Inference Pipeline](#5-ml-inference-pipeline)
6. [Household Water Intelligence Pipeline](#6-household-water-intelligence-pipeline)
7. [Chatbot & Voice Architecture](#7-chatbot--voice-architecture)
8. [Deployment & Reliability Architecture](#8-deployment--reliability-architecture)
9. [Dataset-to-Feature-to-Model Lineage](#9-dataset-to-feature-to-model-lineage)
10. [Complete 34-Operation API Inventory](#10-complete-34-operation-api-inventory)
11. [Key Technical Decisions & Rationale (Documented vs. Inferred)](#11-key-technical-decisions--rationale)

---

## 1. Overall System Architecture

![Overall System Architecture](./01-overall-system-architecture.svg)

*Editable source: [01-overall-system-architecture.mmd](./01-overall-system-architecture.mmd)*

LifeCheck AI is a strictly zero-cost (`₹0/month`) pan-India environmental intelligence and household borewell analysis platform built as a decoupled Next.js 16 frontend and single-worker FastAPI backend.

### Component Inventory & Status

| Layer | Component | Implementation Path | Status |
| :--- | :--- | :--- | :--- |
| **Frontend** | Next.js 16 App Router (6 routes: `/`, `/dashboard`, `/water`, `/map`, `/alerts`, `/chat`), TanStack Query, strict Zod schemas, dual theme (`#000000` pure black + editorial light) | `lifecheckai/frontend/app/` & `components/` | **Implemented & Verified Live** on Vercel (`https://life-check-ai.vercel.app`) |
| **Maps** | Leaflet + OpenStreetMap client raster tiles (replaces Google Maps) | `lifecheckai/frontend/components/map/` | **Implemented & Verified** (zero billing) |
| **Backend API** | FastAPI + Uvicorn (1 worker), 34 API operations, SlowAPI rate limits, GZip, CORS | `lifecheckai/backend/app/main.py` & `routes/` | **Implemented & Verified Locally**; Render Free host **Planned / Unverified** |
| **ML Artifacts** | 4 serialized LightGBM `.joblib` bundles (`8.50 MB` total: v2/v3 + v4 + CPCB v6 + Pan-India AQI v2) | `lifecheckai/backend/models/` | **Implemented & Checked In** |
| **Serving Data** | 8 Zstd-compressed Parquet stores (`4.00 MB` total) + `.audit.json` manifests | `lifecheckai/backend/data/` | **Implemented & Checked In** |
| **Shared State** | Upstash Redis REST / `REDIS_URL` with atomic Lua scripts + 15 s circuit breaker → in-memory `StateStore` | `lifecheckai/backend/app/services/redis_service.py` | **Implemented & Verified Live Locally** (optional) |
| **Free Live APIs** | OpenAQ v3, Open-Meteo + Copernicus CAMS, NASA FIRMS (`VIIRS_NOAA20_NRT`), NDMA SACHET RSS/CAP + IMD S3 fallback | `lifecheckai/backend/app/services/` | **Implemented & Verified Live Locally** |
| **Remote Voice** | ElevenLabs TTS (`JBFqnCBsd6RMkjVDRZzb`) gated on `/v1/user/subscription` free-tier & quota check; browser `speechSynthesis` default | `app/main.py`, `app/config.py`, `frontend/src/lib/voice.ts` | **Implemented & Verified Live Locally** (opt-in via `NEXT_PUBLIC_ENABLE_REMOTE_VOICE=1`) |
| **LLM Providers** | Gemini (`gemini-4-hydrogen`, `gemini-3.5-flash-lite`) + Groq (`openai/gpt-oss-20b`) | `lifecheckai/backend/app/services/gemini_service.py` | **Gated by Default** (`LLM_FREE_TIER_CONFIRMED=false`); deterministic grounded fallback active |
| **Disabled / Removed** | DeepSeek (`ENABLE_DEEPSEEK=false`), Gemini TTS (`ENABLE_GEMINI_TTS=false`), Google Maps/Weather/Pollen, SpaceTimeDB | `app/config.py`, `app/services/maps_service.py` | **Disabled / Removed** (pollen explicitly returns `None`) |

---

## 2. End-to-End Request Flow

![End-to-End Request Flow](./02-end-to-end-request-flow.svg)

*Editable source: [02-end-to-end-request-flow.mmd](./02-end-to-end-request-flow.mmd)*

User actions enter through `SearchBar` or direct route navigation and fan out across three primary backend pipelines, all sharing a unified 3-tier India location resolver (`lifecheckai/backend/app/services/maps_service.py`):

1. **Location Resolution (`resolve_location`):**
   - **Tier 1:** Direct latitude/longitude regex validation constrained to India bounding box (`6–38°N`, `68–98°E`).
   - **Tier 2:** Open-Meteo Geocoding API (`countryCode=IN`) cached in `TTLCache(1024, 3600s)`.
   - **Tier 3 (Offline Fallback):** 19,312 India Post PIN centroids (`india_post_pin_index.parquet`) → 20,127 CGWB station gazetteer (`borewell_latest_index.parquet`) → built-in Indian city/state coordinates.
2. **Path A — Outdoor Conditions & 48h Forecast (`routes/safety.py`):**
   - `GET /api/check-safety` checks `_snapshots` `TTLCache(256, 300s)` and uses a 12-worker `ThreadPoolExecutor` to fetch OpenAQ v3 ground sensors (within 25 km, reusing a shared TLS context; falls back to Open-Meteo Copernicus CAMS regional model) and Open-Meteo weather in parallel. Computes CPCB National AQI (`NAQI`), deterministic risk scores, and persists snapshots to Redis/in-memory state.
   - `GET /api/forecast` merges 48-hour Open-Meteo weather + CAMS air quality, applies Pan-India `aqi_bias_model.joblib` (`v2`, 24 features, `local_station` within 25 km and `pan_india` across the India bbox), and identifies the safest 2-hour outdoor activity window.
3. **Path B — Household Borewell Impact (`routes/water.py`):**
   - `GET /api/water/domestic-impact` uses a 24-hour `TTLCache(512)` protected by 32 striped locks, queries `BallTree` Haversine indexes across 20,127 CGWB wells, 3,840 CGWB 2025 hotspots, and 1,499 CPCB rivers plus IN-GRES (745 districts) and JJM (34 states), runs gated v2/v3/v4 LightGBM forecasts + calibrated BIS exceedance + Podgorski spatial screening + TreeSHAP, and evaluates BIS IS 10500:2012 household rules.
4. **Path C — Grounded Assistant & Voice (`routes/chat.py`, `main.py`):**
   - `POST /api/chat/stream` runs safety-guard filters, critical threshold overrides, and zero-LLM direct-reading regex short-circuits before grounding open questions with snapshot + SACHET + forecast context and streaming Server-Sent Events (`chunk`, `reset`, `metadata`, `cards`, `suggestions`, `done`).
5. **Frontend Contract Validation:** Every API response is parsed through strict Zod schemas (`lifecheckai/frontend/lib/api/domesticWater.ts` & `lib/api/schemas/`) inside TanStack Query hooks before updating UI state.

---

## 3. Data Engineering Pipeline

![Data Engineering Pipeline](./03-data-engineering-pipeline.svg)

*Editable source: [03-data-engineering-pipeline.mmd](./03-data-engineering-pipeline.mmd)*

All heavy geospatial joins, geophysical raster extractions, multi-year panel cleaning, and quality-assurance quarantines run **offline** via deterministic Python scripts so the runtime API only reads compact Zstd-compressed Parquet files (`4.00 MB` checked into Git, zero runtime raster overhead).

### Verified Datasets, Original Sources & Sizes

| Dataset / Store | Original Source & Attribution | Raw Input (Local Only) | Serving / Output Artifact | Verified Dimensions |
| :--- | :--- | :--- | :--- | :--- |
| **CGWB Groundwater Chemistry & Physical** | Central Ground Water Board via [India-WRIS](https://indiawris.gov.in/) | `data/raw/cgwb_chemical/` (`38.0 MB`), `cgwb_physical/` (`19.1 MB`), `cgwb_levels/` (`22.8 MB`) | `borewell_panel.parquet` (local training, `3.35 MB`) + `borewell_latest_index.parquet` (checked in, `2.67 MB`) | Panel: `108,511` rows × `50` cols (`year ≥ 2010`); Latest: `20,127` wells × `94` cols across `31` states/UTs (`100%` GWL match, `16,914` slopes) |
| **NAQUIM Principal Aquifers & NWIC Districts** | CGWB NAQUIM Atlas & NWIC via [India-WRIS](https://indiawris.gov.in/) | `Major_Principal_Aquifer.geojson` (`134.2 MB`), `district_nwic.GeoJSON` (`168.4 MB`) | Joined offline in EPSG:7755 (`within` + 5 km edge fallback) | `20,114 / 20,127` wells matched (`99.935%`) |
| **IMD 0.25° Daily Gridded Rainfall (Phase 2)** | India Meteorological Department (2009–2025, 17 years, 4,964 grid cells/yr) | `data/raw/imd_rainfall/imd_rf25_annual_grid_2009_2025.parquet` | Joined into `borewell_latest_index.parquet` (`2025-12-31`, replacing invalid 2026 CSV) + pre-holdout 2009–2021 climatology | `100.00%` borewell rainfall coverage (`20,127 / 20,127`) |
| **Offline Geophysical Layers (Phase 3)** | Natural Earth 1:10m Coastline · ISRIC SoilGrids 5 km (9 soil layers via IGH) · WorldClim 2.1 SRTM (`5m_elev`) & Bioclim (`10m_bio`) | Extracted offline by `scripts/extract_phase3_geophysics.py` | 26 columns merged into `borewell_latest_index.parquet` | `100.00%` coverage across all `20,127` borewells (zero runtime rasters) |
| **CGWB 2025 Annual Report Hotspots (Phase 2)** | CGWB Annual Ground Water Quality Report 2025 (Annexures, Pre-Monsoon 2024, 83 pp) | Parsed by `scripts/build_cgwb_2025_hotspots.py` | `cgwb_2025_hotspots.parquet` (`96 KB`) + `.audit.json` (checked in) | `3,840` verified exceedance wells across 8 contaminants (`1,512` Nitrate, `421` Fluoride, Uranium, Arsenic, etc.) |
| **CGWB IN-GRES 2025 Extraction Stage (Phase 3)** | CGWB National Compilation on Dynamic Ground Water Resources of India (2023–2025 PDFs) | `data/raw/ingres/` → `scripts/build_ingres_and_jjm_context.py` | `ingres_district_extraction.parquet` (`40 KB`, checked in) | `745` districts across `36` States/UTs (`553` Safe, `94` Over-Exploited, `74` Semi-Critical, `21` Critical, `3` Saline) |
| **JJM WQMIS Rural Supply Context (Phase 3)** | Jal Jeevan Mission WQMIS Parliamentary Annexes (Q1859 & Q6317, FY 2023–26) + UP WQMIS | `data/raw/jjm_wqmis/` → `scripts/build_ingres_and_jjm_context.py` | `jjm_rural_supply_context.parquet` (`8.8 KB`) + `phase3_context_sources.audit.json` | `34` States/UTs (`6,396,322` official lab tests) + UP E. coli (`0.438%`) & Total Coliform (`0.618%`) |
| **CPCB River Water Quality** | Central Pollution Control Board NWMP | `data/raw/cpcb_river/gee_stations_2024.csv` | `cpcb_river_latest.parquet` (`107 KB`, checked in) | `1,499` stations × `23` cols (kept isolated from borewell drinking rules) |
| **CPCB Groundwater Verified Index (Phase 2)** | CPCB NWMP official state-wise GW PDFs (`2019, 2020, 2022, 2024` repaired) | 8 annual CSVs (`water_quality_clean_2016..2024.csv`, excl. 2023) | `cpcb_groundwater_verified_v1.parquet` (`307 KB`) + `.audit.json` (`build_cpcb_index.py --verify`) | `6,813` verified rows (`+1,664` vs. prior `5,149`; `0` shift rows on repaired years; 2021 kept quarantined) |
| **India Post PIN & CPCB Geocoded Stations** | Department of Posts via [data.gov.in](https://data.gov.in/) (2025) & CPCB catalog | `scripts/build_postcode_index.py`, `scripts/pregeocode_stations.py` | `india_post_pin_index.parquet` (`616 KB`) & `stations_geocoded.parquet` (`155 KB`) | `19,312` PIN centroids & `4,327` geocoded CPCB stations |

### Data Quality Quarantine & Documented Exclusions

- **CPCB Phase 2 Repair & 2021 Quarantine (`cpcb_groundwater_verified_v1.audit.json`):** `2019`, `2020`, `2022`, and `2024` were re-parsed from official `cpcb.gov.in` state-wise Ground Water PDFs (`6,813` verified rows, `0` column-shift anomalies on repaired years). **2021 remains honestly quarantined** (Delhi 2021 pH/TDS remain null) because `cpcb.gov.in` serves the Lakes PDF under the 2021 GW link.
- **Absent CGWB Parameters:** Nitrate and fluoride columns remain absent from CGWB India-WRIS exports; the API discloses them in `untested_critical_params` alongside E. coli/Total Coliform and separates calibrated regional geogenic screening & JJM state summaries from household tap tests.
- **Causal Leak Prevention:** Prior-year groundwater levels and pre-holdout IMD 2009–2021 climatology avoid any temporal leakage into 2022–2025 holdout targets.

---

## 4. ML Training Pipelines

LifeCheck AI implements **three independent LightGBM model pipelines**, each trained on distinct datasets, validated with strict temporal/spatial anti-leakage splits, and serialized atomically under `lifecheckai/backend/models/`.

### 4a. Domestic Borewell Suite (v2–v4)

![ML Training Pipeline — Domestic Borewell Suite](./04a-ml-training-domestic-water.svg)

*Editable source: [04a-ml-training-domestic-water.mmd](./04a-ml-training-domestic-water.mmd)*

- **Source Scripts:** `scripts/train_domestic_water_models.py` (v2 baseline), `scripts/benchmark_domestic_water_v3.py` & `package_domestic_water_v3.py` (v3 pH), `scripts/benchmark_phase3_v4.py` & `package_phase3_v4.py` (Phase 3 v4 geophysical models, BIS classifiers, Mondrian conformal, Podgorski spatial screening).
- **Datasets:** `borewell_panel.parquet` (`108,511` samples, 2010–2025), 26 offline geophysical covariates in `borewell_latest_index.parquet`, and `cgwb_2025_hotspots.parquet` (`3,840` exceedance wells).
- **Validation Splits:** Frozen temporal holdout (`train ≤ 2021`, `holdout 2022–2025`) + 5-fold district-disjoint `GroupKFold` (`state|district`).
- **Promoted Phase 3 v4 Models (`models/domestic_water_v4_suite.joblib`, `2.41 MB`, `domestic_water_v4_metrics.json`):**
  - **Geophysical v4 Point Regressors (+13 physical covariates):** Promoted for `hardness` (Temp MAE `135.57 → 133.52`, Spatial `144.51 → 141.28`, Log-R² `0.445`), `tds` (`520.81 → 508.52` / `540.28 → 517.95`, Log-R² `0.265`), `chloride` (`118.23 → 116.75` / `123.61 → 121.07`, Log-R² `0.428`), and `sulphate` (`64.47 → 63.59` / `64.79 → 63.31`, Log-R² `0.257`). Retained v3 dual-regime `pH` (`0.305 / 0.320`), v2 `iron` (`≤ 15 km`), and persistence `alkalinity`.
  - **Re-calibrated BIS Exceedance Classifiers (Isotonic, `< 0.10` ECE gate):** `TDS > 500 mg/L` Temp/Spatial ROC-AUC `0.813 / 0.712`, ECE `0.042 / 0.042` (vs. v3 `0.723 / 0.089`); `Chloride > 250 mg/L` ROC-AUC `0.885 / 0.855`, ECE `0.037 / 0.038` (vs. v3 `0.801 / 0.086`). `Hardness > 200` honestly withheld (`Temp ECE 0.112 > 0.10`).
  - **Mondrian (Regime-Stratified) Conformal Intervals:** Promoted for `chloride` (`-4.53%` narrower than v2 empirical at `82.50%` holdout coverage, fixing v3 Split-CQR's `+211.11%` blowup); empirical bands retained for `hardness`, `tds`, and `ph`.
  - **Podgorski-Style Spatial Geogenic Screening (5-Fold District-Disjoint CV, Zero Lat/Lon):** `Uranium > 30 µg/L` ROC-AUC `0.8898` (ECE `0.0042`), `Arsenic > 10 µg/L` `0.8431` (ECE `0.0050`), `Fluoride > 1.5 mg/L` `0.8019` (ECE `0.0103`), `Nitrate > 45 mg/L` `0.7808` (ECE `0.0151`).
- **Output Artifacts:** `models/domestic_water_suite.joblib` (`5.07 MB`) + `models/domestic_water_v4_suite.joblib` (`2.41 MB`) + SHA-256 linked JSON manifests.

---

### 4b. CPCB Chemical Deterioration Classifier (v6 Repaired)

![ML Training Pipeline — CPCB Chemical Classifier](./04b-ml-training-cpcb-water.svg)

*Editable source: [04b-ml-training-cpcb-water.mmd](./04b-ml-training-cpcb-water.mmd)*

- **Source Script:** `lifecheckai/backend/app/services/ml_service.py` (`build_station_panel`, `train_water_quality_model`).
- **Dataset:** `cpcb_groundwater_verified_v1.parquet` (`6,813` verified rows after Phase 2 repair of 2019/2020/2022/2024; 2021 kept quarantined; filtered to `water_source == 'groundwater'`).
- **Target & Features (`29`):** Binary `will_breach_chemical_bis_next_year`; `9` current + `9` lag-1 + `9` YoY deltas + `2` causal backward `merge_asof` breach rates (`station_breach_rate`, `state_breach_rate`).
- **Phase 2 Retrained v6 Metrics:**
  - 5-Fold Station-Disjoint GroupKFold: **ROC-AUC `0.8718`** (`+0.0264` over pre-repair `0.8454`).
  - Temporal Holdout (2024, expanded 1,044-station holdout): **Accuracy `0.7950`** (`+1.17%`), **ROC-AUC `0.8077`**, **PR-AUC `0.7143`**.
- **Output Artifact:** `models/water_quality_model.joblib` (`632 KB`, version `water-chemical-lightgbm-v6`).

---

### 4c. Pan-India Hourly PM2.5 Bias Correction Regressor (v2)

![ML Training Pipeline — Hourly PM2.5 Bias Model](./04c-ml-training-aqi-bias.svg)

*Editable source: [04c-ml-training-aqi-bias.mmd](./04c-ml-training-aqi-bias.mmd)*

- **Source Script:** `lifecheckai/backend/scripts/train_aqi_bias_model.py` (Phase 1).
- **Dataset:** `320,987` aligned hourly observations across **24 Indian cities × 22 months** pairing **OpenAQ S3** public PM2.5 archives with **Open-Meteo Copernicus CAMS** (`pm2_5`, `pm10`, `NO2`, `O3`, `SO2`, `CO`, `dust`, `aerosol_optical_depth`) and **Open-Meteo ERA5/Historical Weather** (`temperature_2m`, `relative_humidity_2m`, `wind_speed_10m`, `wind_direction_10m`, `boundary_layer_height`, `surface_pressure`).
- **Features (`24`, Zero City-ID Leakage):** `8` CAMS aerosol/gas features + `10` meteorological/physics features (`wind_u`, `wind_v`, `ventilation_index = BLH × wind_speed`, `pm_ratio`, etc.) + `6` spatiotemporal features (`latitude`, `longitude`, IST `local_hour` sin/cos, `day_of_year` sin/cos). Target: `y = actual_pm25 - openmeteo_pm25`.
- **Phase 1 Verified Results (`models/aqi_bias_metrics.json`):**
  - Chronological `80/20` Holdout MAE: **`26.04 → 19.62 µg/m³` (`-24.6%`)**.
  - 24-Fold Leave-One-City-Out (LOCO) Spatial CV MAE: **`25.92 → 22.10 µg/m³` (`-14.7%`)**, improving **`21 / 24`** unseen Indian cities (`pan_india_eligible=True`).
- **Output Artifact:** `models/aqi_bias_model.joblib` (`396 KB`, version `aqi-pm25-residual-lightgbm-v2`).

---

## 5. ML Inference Pipeline

![ML Inference Pipeline](./05-ml-inference-pipeline.svg)

*Editable source: [05-ml-inference-pipeline.mmd](./05-ml-inference-pipeline.mmd)*

All three models follow strict **lazy initialization**, **single-threaded inference** (`num_threads=1`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`), **artifact integrity checks**, and **fail-safe degradation**:

1. **Domestic Borewell Suite (`domestic_water_service.py` & `domestic_water_v3.py`):**
   - Loaded lazily via `load_store()` under `_LOAD_LOCK`; verifies SHA-256 digests of both `domestic_water_suite.joblib` (`5.07 MB`) and `domestic_water_v4_suite.joblib` (`2.41 MB`) against their JSON metric manifests.
   - Dispatches promoted geophysical v4 regressors for `hardness`, `tds`, `chloride`, and `sulphate`, v3 dual-regime for `pH`, v2 (`≤ 15 km`) for `iron`, and `persistence_fallback` for `alkalinity` or stations `> 25 km` away.
   - Emits Mondrian conformal `p10–p90` intervals for `chloride`, empirical residual bands for `hardness`/`tds`/`ph`, native TreeSHAP top-3 drivers, v4 calibrated BIS exceedance probabilities (`TDS > 500`, `Chloride > 250`), and Podgorski spatial screening risks (`Uranium`, `Arsenic`, `Fluoride`, `Nitrate`).
2. **CPCB Chemical Classifier (`ml_service.py`):**
   - Loaded lazily via `_load_model(mtime_ns)` under `_model_lock`, enforcing version `water-chemical-lightgbm-v6` (`632 KB`, trained on `6,813` repaired rows).
   - Constructs the 29-feature station-year vector, scores the worst station, and extracts native TreeSHAP top-3 drivers; degrades cleanly to deterministic BIS status on error.
3. **Pan-India Hourly PM2.5 Bias Corrector (`open_meteo_service.py`):**
   - Loaded lazily via `@lru_cache(maxsize=1)` with version `aqi-pm25-residual-lightgbm-v2` (`396 KB`, `pan_india_eligible=True`).
   - Runs across the entire India bounding box (`6–38°N`, `68–98°E`), tagging `correction_scope="local_station"` within `≤ 25 km` of the 24 reference stations and `"pan_india"` elsewhere; falls back cleanly to raw CAMS `pm2_5` outside India or when core meteorological fields are missing.

---

## 6. Household Water Intelligence Pipeline

![Household Water Intelligence Pipeline](./06-household-water-intelligence.svg)

*Editable source: [06-household-water-intelligence.mmd](./06-household-water-intelligence.mmd)*

The `/water` experience (`GET /api/water/domestic-impact`) separates statistical forecasting (**Layer 1**) from deterministic regulatory and household-impact guidance (**Layer 2**):

- **Spatial Lookup & Confidence Tiers:** `BallTree` Haversine lookup finds the `k=5` nearest CGWB borewells (`20,127` wells), sparse measured-parameter trees (`hardness`, `tds`, `iron`), and nearby CPCB 2024 river stations (`1,499`, surfaced only within `≤ 25 km` as a separate contextual card and **never mixed into drinking-water rules**). Confidence is tiered as `high` (`≤ 10 km`), `medium` (`10–25 km`), or `low` (`> 25 km`, regional fallback with explicit advisory).
- **Observed Chemistry, Geophysics & Context:** Inverse-distance-weighted (IDW) observations within `30 km` (`15 km` for iron), enriched with NAQUIM principal aquifer metadata, water-table depth and OLS depletion slope, official IMD 0.25° 2009–2025 seasonal rainfall (`100%` coverage), IN-GRES 2025 district extraction stage (`745` districts), CGWB 2025 Pre-Monsoon 2024 exceedance hotspots (`≤ 25 km`, `3,840` wells), and state-level JJM WQMIS rural lab summaries (`34` States/UTs, `6.40M` lab tests + UP E. coli/Total Coliform).
- **Layer 2 Deterministic Assessment (`utils/domestic_water_rules.py`):** Evaluated on **both** current regional estimates and 1-year ML forecasts across four household dimensions:
  1. **Drinking (BIS IS 10500:2012, Amendments 1–4):** Acceptable vs. permissible limits (including the BIS Sulphate `> 200 mg/L` Mg `≤ 30 mg/L` rule and Uranium `µg/L` scale flag).
  2. **Bathing (Hair & Skin):** Hardness bands (`<60` Soft → `>300` Severely Hard), pH comfort range, and iron irritation.
  3. **Laundry (Clothes):** Iron staining thresholds (`>0.3` / `>1.0 mg/L`), hardness soap-scum, and TDS residue.
  4. **Appliances & Plumbing:** Scaling risk (`>200 / 300 / 600 mg/L` hardness) and acid-chloride corrosion (`Cl > 250 mg/L` and `pH < 7.0`).
- **Honesty & Prioritized Treatment:** Always discloses absent critical parameters (`Nitrate`, `Fluoride`, `E. coli`, `Total Coliform`) in `untested_critical_params`, emphasizes that regional monitoring cannot substitute for a household tap test, and ranks home interventions (`P1: RO` for `TDS > 500` / `As > 0.01` / `U > 30` or `UV+UF` microbial barrier; iron removal `> 0.3`; softener `> 200`).

---

## 7. Chatbot & Voice Architecture

![Chatbot & Voice Architecture](./07-chatbot-voice-architecture.svg)

*Editable source: [07-chatbot-voice-architecture.mmd](./07-chatbot-voice-architecture.mmd)*

### Grounded Environmental Assistant (`routes/chat.py`, `services/gemini_service.py`, `utils/safety_guard.py`)

Every chat request (`GET /api/ask`, `GET /api/ask/stream`, `POST /api/chat/stream`, plus legacy `/ask` aliases) executes a deterministic safety-first funnel:
1. **Prompt Guard (`_blocked_reason`):** Rejects medical diagnosis, medication/dosage requests, guaranteed future predictions, and self-harm queries before fetching data or calling any provider.
2. **Live Snapshot & Critical Override (`safety_guard.py`):** Fetches the current city safety snapshot; immediately emits deterministic emergency guidance if `AQI > 300`, `Temp ≥ 45°C`, or `TDS > 3,000 mg/L`.
3. **Zero-LLM Direct-Reading Short-Circuit (`_direct_reading`):** Regex-matched numeric queries (AQI, temperature, humidity, UV, TDS, pH) are answered directly from verified live readings with zero LLM latency or quota usage.
4. **Live Grounding (`_add_grounding`):** Appends active NDMA SACHET alerts and Open-Meteo safe outdoor activity windows with explicit source citations.
5. **Free-Tier LLM Gate (`LLM_FREE_TIER_CONFIRMED`):**
   - Currently **`false` by default** because neither Gemini AI Studio nor Groq exposes a programmatic billing-tier endpoint to verify free-tier account status without manual console confirmation.
   - When `false` (active default): routes directly to **Deterministic Grounded Fallback** (`build_fallback_sections` / `_deterministic_template`) preserving all live numbers, alerts, and citations at `₹0` cost.
   - When explicitly enabled (`true`): executes a 12-second-per-provider cascade (`Gemini Primary: gemini-4-hydrogen` → `Gemini Fallback: gemini-3.5-flash-lite` → `Groq: openai/gpt-oss-20b`; `DeepSeek` disabled via `ENABLE_DEEPSEEK=false`), emitting an SSE `reset` event if a stream fails mid-flight before seamlessly falling back to deterministic output.

### Voice Synthesis (`frontend/lib/voice.ts`, `app/main.py /api/voice/speak`)

- **Browser Web Speech API (Default, `₹0`):** `NEXT_PUBLIC_ENABLE_REMOTE_VOICE=0` chunks briefings to `≤ 600` characters and uses local `window.speechSynthesis` (preferring `en-IN` / `en` voices).
- **Optional Remote ElevenLabs TTS (`POST /api/voice/speak`):** Rate-limited to `10/min` (`SlowAPI`), 6-second timeout, serialized by `_speech_lock`. Before spending any characters, calls `GET /v1/user/subscription` (requiring `user_read` permission) and verifies `tier == "free"` and `remaining >= len(text)`; any `401/403`, non-free tier, or insufficient quota returns HTTP `503` and triggers automatic client fallback to browser speech. Default voice ID is `JBFqnCBsd6RMkjVDRZzb` (`eleven_multilingual_v2`, verified live local HTTP `200`, `28,464`-byte MP3). Gemini TTS (`gemini-3.8-flash-lite-tts`) remains disabled (`ENABLE_GEMINI_TTS=false`).

---

## 8. Deployment & Reliability Architecture

![Deployment & Reliability Architecture](./08-deployment-reliability-architecture.svg)

*Editable source: [08-deployment-reliability-architecture.mmd](./08-deployment-reliability-architecture.mmd)*

### Verified vs. Planned Deployment Matrix

| Target | Specification | Current Status | Evidence |
| :--- | :--- | :--- | :--- |
| **GitHub Actions CI** | `.github/workflows/ci.yml` — Backend (Ubuntu, Python 3.12) + Frontend (Ubuntu, Node 22) | **Verified Locally & in CI** | `build_cpcb_index.py --verify` (`6,813` rows), `152` pytest passed, `37` Vitest passed, `tsc`, `eslint`, `next build` (11 routes), 512 MiB swapless cgroup memory test |
| **Vercel Frontend** | Root `lifecheckai/frontend`, Next.js static prerender, `NEXT_PUBLIC_ENABLE_REMOTE_VOICE=0` | **Verified Live** | Live at `https://life-check-ai.vercel.app` |
| **Independent Render Free Backend** | `render.yaml` — Oregon, Python `3.12.10`, `512 MiB` RAM, `uvicorn --workers 1`, `/health`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `AUTO_TRAIN_ON_STARTUP=false`, `ENABLE_SCHEDULER=false` | **Planned / Unverified on Live Render** | Validated in CI using Ubuntu `systemd-run MemoryMax=512M MemorySwapMax=0` (`check_worker_memory.py`: `170.36 MiB` startup RSS, `341.89 MiB` cgroup peak `< 512 MiB`); actual Render service not yet deployed |
| **Upstash Redis REST** | Optional `UPSTASH_REDIS_REST_URL` / `REDIS_URL`, key prefix `lifecheck:v2:`, atomic Lua (`VOTE_SCRIPT`, `LIST_SCRIPT`), TTLs: snapshots `300s`, presence `30s`, reports `24h` | **Verified Live Locally** (Optional) | Two independent `StateStore` clients verified cross-client readback + TTL; falls back cleanly to in-memory `StateStore` on 15 s circuit breaker |

### Memory Discipline & Failure Recovery

- **512 MiB Memory Budget:** Deferred imports for `scikit-learn`, `lightgbm`, and `google.genai`; zero station or ML loading at Uvicorn boot; single-threaded PyArrow reads (`use_threads=False`); offline geophysical extraction (zero runtime rasters); shared CPCB DataFrame lock to prevent duplicate cold allocations; Zstd Parquet artifacts (`4.00 MB` total) and compressed `.joblib` models (`8.50 MB` total).
- **Graceful Degradation:** Every external integration degrades without crashing requests — Redis (`15s` circuit breaker → in-memory), OpenAQ (miss/timeout → Open-Meteo CAMS), NDMA SACHET (RSS error → IMD S3 RSS), Open-Meteo (`502/503/504` → 1 automatic retry), ElevenLabs (`401/403/503` → browser `speechSynthesis`), and LLMs (gated/timeout → deterministic grounded template).

---

## 9. Dataset-to-Feature-to-Model Lineage

![Dataset-to-Feature-to-Model Lineage](./09-dataset-feature-model-lineage.svg)

*Editable source: [09-dataset-feature-model-lineage.mmd](./09-dataset-feature-model-lineage.mmd)*

| Data Source | Features / Signals Derived | Consuming Model / Rule Engine | Backend Service & Endpoints | Frontend Pages |
| :--- | :--- | :--- | :--- | :--- |
| **CGWB Chem/Phys/GWL + NAQUIM + NWIC + IMD 0.25° (2009–25) + SoilGrids + WorldClim + Coastline** (`borewell_latest_index.parquet`, `borewell_panel.parquet`) | 16 v2 causal + v3 spatial/ion + 26 offline geophysical covariates + observed IDW + aquifer/GWL/rainfall | `domestic_water_suite.joblib` + `domestic_water_v4_suite.joblib` (v4 TH/TDS/Cl/SO4, v3 pH, Mondrian Cl, BIS P, Podgorski screening) + BIS IS 10500:2012 rules | `domestic_water_service.py` → `GET /api/water/domestic-impact`; `maps_service.py` gazetteer | `/water`, `/dashboard`, `/chat` |
| **CGWB 2025 Hotspots, IN-GRES 2025, JJM WQMIS & CPCB River 2024** (`cgwb_2025_hotspots`, `ingres_district_extraction`, `jjm_rural_supply_context`, `cpcb_river_latest`) | 3,840 Pre-Monsoon 2024 exceedances (`≤ 25 km`), 745-district extraction stage, 34-state rural lab summaries, 1,499 rivers | Podgorski screening calibration + contextual display (**kept strictly separate from household tap pass/fail**) | `domestic_water_service.py` → `GET /api/water/domestic-impact` | `/water` |
| **CPCB 8 Repaired Annual CSVs** (`cpcb_groundwater_verified_v1.parquet`, `stations_geocoded.parquet`) | 29 station-year features (9 current, 9 lag-1, 9 YoY, 2 causal `merge_asof` breach rates) across `6,813` verified rows (2021 quarantined) | `water_quality_model.joblib` (`LGBMClassifier v6`, CV AUC `0.8718`) + BIS IS 10500 historical rules | `ml_service.py`, `water_service.py` → `/api/water/{predict,trends,nearby,states,stations,model-metrics,analyze}` | `/water`, `/dashboard`, `/chat` |
| **India Post 2025 GeoParquet** (`india_post_pin_index.parquet`) | 19,312 interior PIN centroids + office/district/state labels | Offline coordinate fallback & autocomplete | `maps_service.py` → `GET /api/location-suggestions` + all city-resolved routes | `/`, `/dashboard`, `/water`, `/map`, `/alerts`, `/chat` |
| **OpenAQ S3 (24 cities × 22m) + Live OpenAQ v3 + Open-Meteo / CAMS** | Live PM2.5/PM10/weather + 24 Pan-India hourly bias features (`8` CAMS aerosols/gases, `10` met/BLH/ventilation, lat/lon, IST hour & DOY sin/cos) | `aqi_bias_model.joblib` (`v2`, Pan-India `-14.7%` LOCO MAE, `21/24` cities) + CPCB NAQI + 2h Safe Window | `openaq_service.py`, `open_meteo_service.py`, `air_service.py`, `weather_service.py` → `/api/{check-safety,check-safety-by-coordinates,forecast,cities/live,cities/aqi}` | `/`, `/dashboard`, `/map`, `/alerts`, `/chat` |
| **NASA FIRMS (VIIRS) & NDMA SACHET / IMD RSS** | 24h fire detections (FRP, confidence, coords) + CAP/RSS official bulletins | Deterministic hazard filters + grounded chat context | `firms_service.py`, `sachet_service.py`, `gemini_service.py`, `redis_service.py` → `/api/hazards/fires`, `/api/alerts/live`, `/api/chat/stream`, `/realtime/*` | `/map`, `/alerts`, `/chat`, `/dashboard` |

---

## 10. Complete 34-Operation API Inventory

All **34 API operations** were verified live locally (`HTTP 200`, isolated write state; see [PRODUCTION_REPAIR_REPORT.md](../../PRODUCTION_REPAIR_REPORT.md)):

| Router / Module | Count | Endpoints |
| :--- | :---: | :--- |
| **Core & Telemetry** (`app/main.py`) | 4 | `GET /`, `GET /health`, `GET /api/health/metrics`, `POST /api/voice/speak` |
| **Conditions, Forecast & Search** (`routes/safety.py`, `alerts.py`, `history.py`) | 9 | `GET /api/check-safety`, `GET /api/check-safety-by-coordinates`, `GET /api/cities/live`, `GET /api/cities/aqi`, `GET /api/location-suggestions`, `GET /api/forecast`, `GET /api/hazards/fires`, `GET /api/alerts/live`, `GET /api/history` |
| **Domestic & Historical Water** (`routes/water.py`) | 8 | `GET /api/water/domestic-impact`, `GET /api/water/states`, `GET /api/water/stations`, `GET /api/water/predict`, `GET /api/water/trends`, `GET /api/water/nearby`, `GET /api/water/model-metrics`, `GET /api/water/analyze` |
| **Chat & Safety Rules** (`routes/chat.py`) | 6 | `GET /api/ask`, `GET /ask`, `GET /api/ask/stream`, `GET /ask/stream`, `POST /api/chat/stream`, `GET /api/safety-rules` |
| **Realtime Community & Presence** (`routes/realtime.py`) | 7 | `GET /realtime/presence`, `POST /realtime/presence`, `POST /realtime/crowd-report`, `GET /realtime/crowd-reports`, `GET /realtime/activity`, `PUT /realtime/crowd-report/{report_id}/upvote`, `GET /realtime/snapshot` |

---

## 11. Key Technical Decisions & Rationale

| Decision Area | Chosen Approach | Rationale & Provenance |
| :--- | :--- | :--- |
| **Tabular ML Algorithm** | **LightGBM** across all 4 bundles (point regressors, BIS/CPCB/screening classifiers, Pan-India PM2.5 residual regressor) | **(Documented)** Native handling of missing (`NaN`) chemical readings without fabricating untested parameters, fast single-threaded CPU inference (`num_threads=1`), native exact TreeSHAP (`pred_contrib=True`) without a separate SHAP library, and compact `compress=3` `.joblib` bundles (`8.50 MB` total). **(Inferred)** Avoids PyTorch/TensorFlow memory bloat that would exceed the `512 MiB` Render Free RAM ceiling. |
| **Gated v2/v3/v4 Domestic Promotion** | Promote Phase 3 v4 geophysical point models (`hardness`, `tds`, `chloride`, `sulphate`), v4 BIS classifiers (`TDS`, `Chloride`), Mondrian `chloride` intervals, and 4 Podgorski spatial screening models; keep v3 `pH`, v2 `iron` (`≤ 15 km`), persistence `alkalinity`, and empirical bands elsewhere | **(Documented in `V3_REVIEW.md` & `domestic_water_v4_metrics.json`)** Every candidate faced frozen temporal + district-disjoint spatial benchmarks; candidates that failed MAE, calibration (`Hardness > 200` `ECE 0.112 > 0.10`), or interval width gates were withheld rather than shipped for novelty. |
| **Storage & Geospatial Indexing** | **Zstd Parquet** + offline geophysical extraction + in-memory `scikit-learn` Haversine `BallTree` | **(Documented)** Offline preprocessing collapses `>600 MB` of raw CSVs, GeoJSONs, SoilGrids/WorldClim rasters, and official PDFs into `4.00 MB` of checked-in serving Parquets with zero runtime raster overhead. **(Inferred)** Eliminates external PostGIS database cost and cold-connection latency on free tiers. |
| **Single-Worker Lazy Boot** | `uvicorn --workers 1`, deferred ML/SDK imports, `OPENBLAS_NUM_THREADS=1`, single-threaded PyArrow | **(Documented in `PRODUCTION_REPAIR_REPORT.md` & `render.yaml`)** Keeps Linux cold startup at `170.36 MiB` RSS and concurrent 6-thread cgroup peak at `341.89 MiB`, safely within the `512 MiB` swapless Render Free limit. |
| **Zero-Billing Mapping & Weather** | **Leaflet + OpenStreetMap** tiles + **Open-Meteo / CAMS** + **OpenAQ v3** | **(Documented)** Removes mandatory Google Cloud billing (Maps, Weather, Pollen) and SpaceTimeDB while maintaining pan-India coverage, clear attribution, and explicit disclosure when Indian pollen data is unsupported (`None`). |
| **Strict Free-Tier LLM & Voice Gating** | `LLM_FREE_TIER_CONFIRMED=false` + deterministic grounded chat; browser `speechSynthesis` default + ElevenLabs `/v1/user/subscription` pre-flight check | **(Documented in `PRODUCTION_REPAIR_REPORT.md`)** Prevents accidental paid usage when provider APIs lack billing-tier endpoints (Gemini/Groq) and protects ElevenLabs free credits (`10,000` chars) against permission/quota errors with zero user-facing downtime. |
| **Two-Layer Water Architecture** | Separate Layer 1 statistical forecasts from Layer 2 deterministic BIS IS 10500:2012 rules & explicit `untested_critical_params` | **(Documented in `README.md` & `domestic_water_rules.py`)** Regulatory pass/fail and home-treatment guidance must remain transparent, auditable, and strictly faithful to BIS thresholds even if an ML model falls back to persistence, while preventing users from mistaking missing nitrate/fluoride/microbial data for "safe". |
| **Optional Redis + Circuit Breaker** | Upstash Redis REST (`15s` circuit breaker → in-memory `StateStore`) | **(Documented in `redis_service.py`)** Enables cross-request community reports and presence persistence via atomic Lua scripts when configured, while allowing 100% keyless local operation and resilient degradation during Redis outages. |
