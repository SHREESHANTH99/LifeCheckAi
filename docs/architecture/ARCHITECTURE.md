# LifeCheck AI — System, Data & ML Architecture

> **Scope & Verification Policy:** Every component, file path, dataset size, feature count, hyperparameter, and evaluation metric in this document is traced directly from the repository source code, checked-in Parquet metadata, JSON audit/metric manifests, and verification reports. Components are explicitly categorized as **Implemented & Verified**, **Planned / Unverified**, **Gated by Default**, or **Disabled / Removed**. Architectural rationales distinguish **(Documented)** decisions (explicitly stated in repo docs, code comments, or reports) from **(Inferred)** engineering decisions.

---

## Table of Contents

1. [Overall System Architecture](#1-overall-system-architecture)
2. [End-to-End Request Flow](#2-end-to-end-request-flow)
3. [Data Engineering Pipeline](#3-data-engineering-pipeline)
4. [ML Training Pipelines (3 Separate Models)](#4-ml-training-pipelines)
   - [4a. Domestic Borewell Suite (v2 + v3)](#4a-domestic-borewell-suite-v2--v3)
   - [4b. CPCB Chemical Deterioration Classifier (v6)](#4b-cpcb-chemical-deterioration-classifier-v6)
   - [4c. Hourly PM2.5 Bias Correction Regressor (v1)](#4c-hourly-pm25-bias-correction-regressor-v1)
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
| **Frontend** | Next.js 16 App Router (6 routes: `/`, `/dashboard`, `/water`, `/map`, `/alerts`, `/chat`), TanStack Query, Zod schemas, dual theme (`#000000` pure black + editorial light) | `lifecheckai/frontend/src/` | **Implemented & Verified Live** on Vercel (`https://life-check-ai.vercel.app`) |
| **Maps** | Leaflet + OpenStreetMap client raster tiles (replaces Google Maps) | `lifecheckai/frontend/src/components/map/` | **Implemented & Verified** (zero billing) |
| **Backend API** | FastAPI + Uvicorn (1 worker), 34 API operations, SlowAPI rate limits, GZip, CORS | `lifecheckai/backend/app/main.py` & `routes/` | **Implemented & Verified Locally**; Render Free host **Planned / Unverified** |
| **ML Artifacts** | 3 serialized LightGBM `.joblib` bundles (`5.77 MB` total) | `lifecheckai/backend/models/` | **Implemented & Checked In** |
| **Serving Data** | 5 Zstd-compressed Parquet stores (`2.80 MB` total) + `.audit.json` | `lifecheckai/backend/data/` | **Implemented & Checked In** |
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
   - `GET /api/forecast` merges 48-hour Open-Meteo weather + CAMS air quality, applies `aqi_bias_model.joblib` **only within 25 km** of the 4 trained metro stations, and identifies the safest 2-hour outdoor activity window.
3. **Path B — Household Borewell Impact (`routes/water.py`):**
   - `GET /api/water/domestic-impact` uses a 24-hour `TTLCache(512)` protected by 32 striped locks, queries `BallTree` Haversine indexes, runs gated LightGBM forecasts + calibrated exceedance classifiers + TreeSHAP, and evaluates BIS IS 10500:2012 household rules.
4. **Path C — Grounded Assistant & Voice (`routes/chat.py`, `main.py`):**
   - `POST /api/chat/stream` runs safety-guard filters, critical threshold overrides, and zero-LLM direct-reading regex short-circuits before grounding open questions with snapshot + SACHET + forecast context and streaming Server-Sent Events (`chunk`, `reset`, `metadata`, `cards`, `suggestions`, `done`).
5. **Frontend Contract Validation:** Every API response is parsed through Zod schemas (`lifecheckai/frontend/src/lib/api/schemas/`) inside TanStack Query hooks before updating UI state.

---

## 3. Data Engineering Pipeline

![Data Engineering Pipeline](./03-data-engineering-pipeline.svg)

*Editable source: [03-data-engineering-pipeline.mmd](./03-data-engineering-pipeline.mmd)*

All heavy geospatial joins, multi-year panel cleaning, and quality-assurance quarantines run **offline** via deterministic Python scripts so the runtime API only reads compact Zstd-compressed Parquet files (`2.80 MB` checked into Git).

### Verified Datasets, Original Sources & Sizes

| Dataset / Store | Original Source & Attribution | Raw Input (Local Only) | Serving / Output Artifact | Verified Dimensions |
| :--- | :--- | :--- | :--- | :--- |
| **CGWB Groundwater Chemistry** | Central Ground Water Board via [India-WRIS](https://indiawris.gov.in/) | `data/raw/cgwb_chemical/` — 31 state CSVs (`37.97 MB`, 1961–2025) | `borewell_panel.parquet` (local training, `3.35 MB`) + `borewell_latest_index.parquet` (checked in, `1.66 MB`) | Panel: `108,511` rows × `50` cols (`year ≥ 2010`); Latest: `20,127` wells × `68` cols across `31` states/UTs |
| **CGWB Physical Parameters** | Central Ground Water Board via [India-WRIS](https://indiawris.gov.in/) | `data/raw/cgwb_physical/` — 31 CSVs (`19.11 MB`) | Merged into borewell panel & latest index | Temperature & turbidity enrichment |
| **CGWB Groundwater Levels** | Central Ground Water Board via [India-WRIS](https://indiawris.gov.in/) | `data/raw/cgwb_levels/` — 31 quarterly CSVs (`22.81 MB`, 2021–2025) | Joined via BallTree ≤25 km + district fallback | `100%` (20,127/20,127) GWL match; OLS depletion slope on `16,914` wells (`≥3` obs, `≥1 yr` span) |
| **NAQUIM Principal Aquifers** | CGWB NAQUIM Atlas via [India-WRIS](https://indiawris.gov.in/) | `data/raw/cgwb_aquifers/Major_Principal_Aquifer.geojson` (`134.21 MB`) | Joined in EPSG:7755 (`within` + 5 km edge fallback) | `20,114 / 20,127` wells matched (`99.935%`) |
| **NWIC District Boundaries** | National Water Informatics Centre | `data/raw/boundaries/district_nwic.GeoJSON` (`168.36 MB`) | District canonicalization in EPSG:7755 (`state_NWIC` `49.66 MB` & `subdistrict_NWIC` `315.01 MB` unused) | Standardized state/district aliases |
| **IMD Daily District Rainfall** | India Meteorological Department | `data/raw/imd_rainfall/rainfall_districtwise_daily_imd.csv` (`13.55 MB`, Aug–Dec 2026) | Display-only seasonal rainfall context in `borewell_latest_index.parquet` | **Excluded from ML training** (future-dated seasonal context only) |
| **CPCB River Water Quality** | Central Pollution Control Board NWMP | `data/raw/cpcb_river/` — 13 annual CSVs (`2.11 MB`, 2012–2024; only `gee_stations_2024.csv` used) | `cpcb_river_latest.parquet` (`107 KB`, checked in) | `1,499` stations × `23` cols (kept isolated from borewell drinking rules) |
| **CPCB Groundwater Verified Index** | CPCB National Water Quality Monitoring Programme ([2018 PDF p.12](https://cpcb.nic.in/wqm/2018/NWMP_DATA_2018.pdf#page=12)) | 8 annual CSVs (`water_quality_clean_2016..2024.csv`, excluding 2023) | `cpcb_groundwater_verified_v1.parquet` (`259 KB`) + `.audit.json` (checked in; verified in CI via `build_cpcb_index.py --verify`) | `5,149` verified rows × `39` cols |
| **India Post PIN Code Index** | Department of Posts via [data.gov.in](https://data.gov.in/) (GODL-India, 2025 GeoParquet) | Local GeoParquet → `scripts/build_postcode_index.py` (`unary_union` → interior `representative_point()`) | `india_post_pin_index.parquet` (`616 KB`, checked in) | `19,312` PIN codes × `5` cols |
| **CPCB Geocoded Stations** | CPCB NWMP station catalog | `scripts/pregeocode_stations.py` | `stations_geocoded.parquet` (`155 KB`, checked in) | `4,327` geocoded rows × `8` cols |

### Data Quality Quarantine & Documented Exclusions

- **CPCB Column-Shift Quarantine (`cpcb_groundwater_verified_v1.audit.json`):** `build_cpcb_index.py` enforces physical bounds (`pH 0–14`, `Temp -5–100°C`, non-negative concentrations), triplet consistency (`Min ≤ Mean ≤ Max`), and separates censored values from true zeros. Documented source correction: Alipur station `3477` (`2018 PDF p.12` → `pH 7.8`, `EC 2,870`). Quarantined column-shift anomalies (nulled rather than silently guessed):
  - **2019:** `425` pH-in-conductivity rows.
  - **2020:** `150` TDS-in-fluoride rows.
  - **2021:** `1,901` pH values, `1,244` TDS values, and `1,532` temperature values quarantined; **Delhi 2021 pH and TDS remain null** pending original table verification.
  - **2024:** `97` low-TDS/EC contradiction rows and `17` pH-in-temperature rows.
- **Absent CGWB Parameters:** Nitrate and fluoride columns are absent from the CGWB India-WRIS exports; the system never fabricates them and explicitly exposes them in `untested_critical_params` alongside E. coli and total coliform.
- **Causal Leak Prevention:** Prior-year groundwater levels (`prior_year` GWL and slope) are strictly shifted backward so future depth measurements never leak into historical chemical target years.

---

## 4. ML Training Pipelines

LifeCheck AI implements **three independent LightGBM model pipelines**, each trained on distinct datasets, validated with strict temporal/spatial anti-leakage splits, and serialized atomically under `lifecheckai/backend/models/`.

### 4a. Domestic Borewell Suite (v2 + v3)

![ML Training Pipeline — Domestic Borewell Suite](./04a-ml-training-domestic-water.svg)

*Editable source: [04a-ml-training-domestic-water.mmd](./04a-ml-training-domestic-water.mmd)*

- **Source Scripts:** `scripts/train_domestic_water_models.py` (v2 baseline), `scripts/benchmark_domestic_water_v3.py` (v3 candidate benchmark), `scripts/package_domestic_water_v3.py` (strict gate promotion & bundling), `app/services/domestic_water_features.py`.
- **Dataset:** `borewell_panel.parquet` (`108,511` samples, 2010–2025).
- **7 Targets:** `hardness`, `tds`, `chloride`, `ph`, `iron`, `sulphate`, `alkalinity` (`nitrate` and `fluoride` untrained due to source absence).
- **v2 Baseline Architecture:** `16` causal features (9 location/aquifer/prior-year GWL/season + 6 lags + 1 `idw5_other_stations`), `25%` random lag dropout during training, `99.5%` target cap, `log1p` transform (identity for pH), `LGBMRegressor(n_estimators=240, max_depth=6, num_leaves=31, learning_rate=0.05, min_child_samples=25, subsample=0.85, colsample_bytree=0.85)`.
- **Validation Splits:** Temporal holdout (`train ≤ 2021`, `holdout 2022–2025` with history frozen) + 5-fold district-disjoint `GroupKFold` (`state|district`, all 6 lag features masked).
- **v3 Benchmark & Strict Promotion Gates (`V3_REVIEW.md`, `models/domestic_water_metrics.json`):**
  - Extended features: 8-NN distances/values, multi-radius IDW (`15 / 50 / 150 km`), neighbor IQR/STD, same-aquifer IDW5, `30°/45°/60°` coordinate rotations, and stoichiometric ion ratios (`TH`, `TDS/EC`, `Ca/Mg`, `Cl/SO4`, `Cl/Alk`).
  - **Promoted to Production:**
    - **v3 Dual-Regime pH Point Model** (monitored residual + spatial RFSI, Huber loss): Temporal MAE `0.305` (vs. v2 `0.308`, `-0.79%`, `+24.02%` skill vs. persistence); Spatial CV MAE `0.320` (vs. v2 `0.325`).
    - **2 Isotonic-Calibrated Monotone Binary Exceedance Classifiers** (gated `≤ 25 km`):
      - `TDS > 500 mg/L`: Temporal / Spatial ROC-AUC `0.723 / 0.686`, PR-AUC `0.757 / 0.755`, Brier `0.226 / 0.230`, ECE `0.089 / 0.054`.
      - `Chloride > 250 mg/L`: Temporal / Spatial ROC-AUC `0.801 / 0.785`, PR-AUC `0.483 / 0.451`, Brier `0.112 / 0.114`, ECE `0.086 / 0.053`.
  - **Retained from v2:** Point regressors for `hardness` (MAE `135.57 / 144.51`), `tds` (`520.81 / 540.28`), `chloride` (`118.23 / 123.61`), `sulphate` (`64.47 / 64.79`), `iron` (`0.209 / 0.229`, gated `≤ 15 km`); `alkalinity` stays on **persistence** (v2 MAE `165.53` missed persistence `108.02`); empirical signed residual `p10–p90` bands (`~80%` holdout coverage).
  - **Rejected / Withheld v3 Experiments:** v3 point models for all 6 non-pH targets (missed MAE gate or negative spatial R² `-0.017` for iron), `Hardness > 200` classifier (`ECE 0.150 > 0.10`), `Iron > 0.3` classifier (only 2 positive calibration rows in 2021), all 4 Split-Conformal Quantile Regression intervals (`13.88%–211.11%` wider than v2 empirical bands), aquifer residual smoothing, and EC-anchored TDS.
- **Output Artifacts:** `models/domestic_water_suite.joblib` (`5.07 MB`, `compress=3`, `< 12 MB` budget gate) + `models/domestic_water_metrics.json` (`71.7 KB`, linked via SHA-256).

---

### 4b. CPCB Chemical Deterioration Classifier (v6)

![ML Training Pipeline — CPCB Chemical Classifier](./04b-ml-training-cpcb-water.svg)

*Editable source: [04b-ml-training-cpcb-water.mmd](./04b-ml-training-cpcb-water.mmd)*

- **Source Script:** `lifecheckai/backend/app/services/ml_service.py` (`build_station_panel`, `train_water_quality_model`).
- **Dataset:** `cpcb_groundwater_verified_v1.parquet` (`5,149` verified rows across 2016–2022 & 2024, filtered to `water_source == 'groundwater'`).
- **Target:** Binary `will_breach_chemical_bis_next_year` (shifted `-1` next observed station-year BIS IS 10500 chemical exceedance across `tds`, `ph` min/max, `fluoride`, `arsenic`, `nitrate`, `bod`, `conductivity`; untested parameters remain `NaN`).
- **Features (`29`):** `9` current readings + `9` lag-1 readings + `9` year-over-year deltas (`(curr - lag1) / years_elapsed`) + `2` strictly causal cumulative breach rates (`station_breach_rate`, `state_breach_rate`) computed via backward `merge_asof(..., allow_exact_matches=False)`.
- **Validation & Hyperparameters:** Temporal holdout (`target_year ≤ 2022` → `2024`) + 5-fold station-disjoint `GroupKFold` (breach histories refit inside every fold). `LGBMClassifier(objective="binary", n_estimators=200, learning_rate=0.05, max_depth=5, num_leaves=15, min_child_samples=20, colsample_bytree=0.8, subsample=0.8, subsample_freq=1, reg_lambda=1.0, random_state=42)`.
- **Verified v6 Metrics (`PRODUCTION_REPAIR_REPORT.md`):**
  - Temporal Holdout (2024): **ROC-AUC `0.8418`**, **PR-AUC `0.7262`**, **Accuracy `0.7833`**.
  - 5-Fold Station-Disjoint GroupKFold: **ROC-AUC `0.8454`** (lower than v5's `0.8663`; documented as warranting caution on unseen monitoring stations).
- **Output Artifact:** `models/water_quality_model.joblib` (`489 KB`, version `water-chemical-lightgbm-v6`).

---

### 4c. Hourly PM2.5 Bias Correction Regressor (v1)

![ML Training Pipeline — Hourly PM2.5 Bias Model](./04c-ml-training-aqi-bias.svg)

*Editable source: [04c-ml-training-aqi-bias.mmd](./04c-ml-training-aqi-bias.mmd)*

- **Source Script:** `lifecheckai/backend/scripts/train_aqi_bias_model.py`.
- **Dataset:** Live 60-day aligned hourly observations pairing **OpenAQ v3** fixed ground PM2.5 sensors (`parameter_id=2`, within `25 km`, `≥24` aligned hours/city) across 4 Indian metros (`Delhi`, `Mumbai`, `Bengaluru`, `Chennai`) against **Open-Meteo Copernicus CAMS** air quality + **Open-Meteo Historical Forecast** weather.
- **Alignment & Features (`11`):** UTC hourly alignment (`floor(period_start + 30 min)`), finite `actual_pm25 ≥ 0`; `4` CAMS pollutants (`pm2_5`, `pm10`, `nitrogen_dioxide`, `ozone`) + `4` weather variables (`temperature_2m`, `relative_humidity_2m`, `wind_speed_10m`, `wind_direction_10m`) + `city_code (0–3)` + cyclical IST (`UTC+5:30`) `local_hour_sin` & `local_hour_cos`.
- **Target:** Residual `y = actual_pm25 - openmeteo_pm25`.
- **Validation & Hyperparameters:** Strict chronological `80/20` split across distinct UTC timestamps. `LGBMRegressor(objective="regression_l1", n_estimators=150, num_leaves=15, learning_rate=0.05, reg_lambda=1.0, random_state=42, n_jobs=2)`.
- **Output Artifact:** `models/aqi_bias_model.joblib` (`219 KB`, version `aqi-pm25-residual-lightgbm-v1`, containing trained booster, trained station coordinates, city codes, and MAE reduction metrics).

---

## 5. ML Inference Pipeline

![ML Inference Pipeline](./05-ml-inference-pipeline.svg)

*Editable source: [05-ml-inference-pipeline.mmd](./05-ml-inference-pipeline.mmd)*

All three models follow strict **lazy initialization**, **single-threaded inference** (`num_threads=1`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`), **artifact integrity checks**, and **fail-safe degradation**:

1. **Domestic Borewell Suite (`domestic_water_service.py` & `domestic_water_v3.py`):**
   - Loaded lazily via `load_store()` under `_LOAD_LOCK`; verifies `domestic_water_suite.joblib` SHA-256 digest against `domestic_water_metrics.json`.
   - Applies explicit spatial/target gates before inference: `alkalinity` always returns `persistence_fallback`; `iron` requires a measured well within `≤ 15 km`; coordinates `> 25 km` from any well fall back to persistence; `pH` dispatches to v3 monitored-residual (when lag exists) or spatial RFSI (when unmonitored).
   - Computes native LightGBM TreeSHAP (`pred_contrib=True`) top-3 drivers on `hardness` and `tds`, isotonic calibrated exceedance probabilities (`TDS > 500`, `Chloride > 250`, gated `≤ 25 km`), and empirical signed `p10–p90` residual bands stratified by lag availability (`expm1` inverse; `pH` clipped `0–14`).
2. **CPCB Chemical Classifier (`ml_service.py`):**
   - Loaded lazily via `_load_model(mtime_ns)` under `_model_lock`, enforcing version `water-chemical-lightgbm-v6`.
   - Constructs the 29-feature station-year vector, scores the worst station in the requested state/selection, and extracts native TreeSHAP top-3 log-odds drivers. On load or inference error, marks `deterioration_model_status="unavailable"` while preserving deterministic BIS IS 10500 assessments.
3. **Hourly PM2.5 Bias Corrector (`open_meteo_service.py`):**
   - Loaded lazily via `@lru_cache(maxsize=1)` with version check `aqi-pm25-residual-lightgbm-v1`.
   - Strictly gated to coordinates within `25 km` Haversine distance of one of the 4 trained metro stations; everywhere else (or if the bundle is missing), serves unmodified Open-Meteo CAMS `pm2_5` with `bias_corrected=false`.

---

## 6. Household Water Intelligence Pipeline

![Household Water Intelligence Pipeline](./06-household-water-intelligence.svg)

*Editable source: [06-household-water-intelligence.mmd](./06-household-water-intelligence.mmd)*

The `/water` experience (`GET /api/water/domestic-impact`) separates statistical forecasting (**Layer 1**) from deterministic regulatory and household-impact guidance (**Layer 2**):

- **Spatial Lookup & Confidence Tiers:** `BallTree` Haversine lookup finds the `k=5` nearest CGWB borewells (`20,127` wells), sparse measured-parameter trees (`hardness`, `tds`, `iron`), and nearby CPCB 2024 river stations (`1,499`, surfaced only within `≤ 25 km` as a separate contextual card and **never mixed into drinking-water rules**). Confidence is tiered as `high` (`≤ 10 km`), `medium` (`10–25 km`), or `low` (`> 25 km`, regional fallback with explicit advisory).
- **Observed Chemistry & Hydrogeological Context:** Inverse-distance-weighted (IDW) observations within `30 km` (`15 km` for iron), enriched with NAQUIM principal aquifer metadata, water-table depth and OLS depletion slope, and IMD 2026 seasonal rainfall context.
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

### Voice Synthesis (`frontend/src/lib/voice.ts`, `app/main.py /api/voice/speak`)

- **Browser Web Speech API (Default, `₹0`):** `NEXT_PUBLIC_ENABLE_REMOTE_VOICE=0` chunks briefings to `≤ 600` characters and uses local `window.speechSynthesis` (preferring `en-IN` / `en` voices).
- **Optional Remote ElevenLabs TTS (`POST /api/voice/speak`):** Rate-limited to `10/min` (`SlowAPI`), 6-second timeout, serialized by `_speech_lock`. Before spending any characters, calls `GET /v1/user/subscription` (requiring `user_read` permission) and verifies `tier == "free"` and `remaining >= len(text)`; any `401/403`, non-free tier, or insufficient quota returns HTTP `503` and triggers automatic client fallback to browser speech. Default voice ID is `JBFqnCBsd6RMkjVDRZzb` (`eleven_multilingual_v2`, verified live local HTTP `200`, `28,464`-byte MP3). Gemini TTS (`gemini-3.8-flash-lite-tts`) remains disabled (`ENABLE_GEMINI_TTS=false`).

---

## 8. Deployment & Reliability Architecture

![Deployment & Reliability Architecture](./08-deployment-reliability-architecture.svg)

*Editable source: [08-deployment-reliability-architecture.mmd](./08-deployment-reliability-architecture.mmd)*

### Verified vs. Planned Deployment Matrix

| Target | Specification | Current Status | Evidence |
| :--- | :--- | :--- | :--- |
| **GitHub Actions CI** | `.github/workflows/ci.yml` — Backend (Ubuntu, Python 3.12) + Frontend (Ubuntu, Node 22) | **Verified Passing** | `build_cpcb_index.py --verify` (`5,149` rows), `139` pytest passed, `36` Vitest passed, `tsc`, `eslint`, `next build` (11 routes), 512 MiB swapless cgroup memory test |
| **Vercel Frontend** | Root `lifecheckai/frontend`, Next.js static prerender, `NEXT_PUBLIC_ENABLE_REMOTE_VOICE=0` | **Verified Live** | Live at `https://life-check-ai.vercel.app` |
| **Independent Render Free Backend** | `render.yaml` — Oregon, Python `3.12.10`, `512 MiB` RAM, `uvicorn --workers 1`, `/health`, `OPENBLAS_NUM_THREADS=1`, `OMP_NUM_THREADS=1`, `AUTO_TRAIN_ON_STARTUP=false`, `ENABLE_SCHEDULER=false` | **Planned / Unverified on Live Render** | Validated in CI using Ubuntu `systemd-run MemoryMax=512M MemorySwapMax=0` (`check_worker_memory.py`: `170.36 MiB` startup RSS, `341.89 MiB` cgroup peak `< 512 MiB`); actual Render service not yet deployed |
| **Upstash Redis REST** | Optional `UPSTASH_REDIS_REST_URL` / `REDIS_URL`, key prefix `lifecheck:v2:`, atomic Lua (`VOTE_SCRIPT`, `LIST_SCRIPT`), TTLs: snapshots `300s`, presence `30s`, reports `24h` | **Verified Live Locally** (Optional) | Two independent `StateStore` clients verified cross-client readback + TTL; falls back cleanly to in-memory `StateStore` on 15 s circuit breaker |

### Memory Discipline & Failure Recovery

- **512 MiB Memory Budget:** Deferred imports for `scikit-learn`, `lightgbm`, and `google.genai`; zero station or ML loading at Uvicorn boot; single-threaded PyArrow reads (`use_threads=False`); shared CPCB DataFrame lock to prevent duplicate cold allocations; Zstd Parquet artifacts (`2.80 MB` total) and compressed `.joblib` models (`5.77 MB` total).
- **Graceful Degradation:** Every external integration degrades without crashing requests — Redis (`15s` circuit breaker → in-memory), OpenAQ (miss/timeout → Open-Meteo CAMS), NDMA SACHET (RSS error → IMD S3 RSS), Open-Meteo (`502/503/504` → 1 automatic retry), ElevenLabs (`401/403/503` → browser `speechSynthesis`), and LLMs (gated/timeout → deterministic grounded template).

---

## 9. Dataset-to-Feature-to-Model Lineage

![Dataset-to-Feature-to-Model Lineage](./09-dataset-feature-model-lineage.svg)

*Editable source: [09-dataset-feature-model-lineage.mmd](./09-dataset-feature-model-lineage.mmd)*

| Data Source | Features / Signals Derived | Consuming Model / Rule Engine | Backend Service & Endpoints | Frontend Pages |
| :--- | :--- | :--- | :--- | :--- |
| **CGWB Chem/Phys/GWL + NAQUIM + NWIC + IMD 2026** (`borewell_latest_index.parquet`, `borewell_panel.parquet`) | 16 v2 causal features + v3 spatial/ion features + observed IDW + aquifer/GWL/rainfall context | `domestic_water_suite.joblib` (v2 6-target LGBM + v3 pH + TDS/Cl isotonic classifiers) + BIS IS 10500:2012 rules | `domestic_water_service.py` → `GET /api/water/domestic-impact`; `maps_service.py` gazetteer | `/water`, `/dashboard`, `/chat` |
| **CPCB River 2024 CSV** (`cpcb_river_latest.parquet`) | Nearest surface river station within `≤ 25 km` (DO, BOD, pH, coliform) | Contextual display only (**excluded from drinking rules**) | `domestic_water_service.py` → `GET /api/water/domestic-impact` | `/water` (Separate River Card) |
| **CPCB 8 Annual CSVs** (`cpcb_groundwater_verified_v1.parquet`, `stations_geocoded.parquet`) | 29 station-year features (9 current, 9 lag-1, 9 YoY, 2 causal `merge_asof` breach rates) + verified historical trends | `water_quality_model.joblib` (`LGBMClassifier v6`) + BIS IS 10500 historical rules | `ml_service.py`, `water_service.py` → `/api/water/{predict,trends,nearby,states,stations,model-metrics,analyze}` | `/water`, `/dashboard`, `/chat` |
| **India Post 2025 GeoParquet** (`india_post_pin_index.parquet`) | 19,312 interior PIN centroids + office/district/state labels | Offline coordinate fallback & autocomplete | `maps_service.py` → `GET /api/location-suggestions` + all city-resolved routes | `/`, `/dashboard`, `/water`, `/map`, `/alerts`, `/chat` |
| **OpenAQ v3 + Open-Meteo / CAMS** (Live + 60-day historical) | Live PM2.5/PM10/weather + 11 hourly bias features (`4` air, `4` weather, `city_code`, IST `sin/cos`) | `aqi_bias_model.joblib` (`≤ 25 km` of 4 metros) + CPCB NAQI + 2h Safe Window | `openaq_service.py`, `open_meteo_service.py`, `air_service.py`, `weather_service.py` → `/api/{check-safety,check-safety-by-coordinates,forecast,cities/live,cities/aqi}` | `/`, `/dashboard`, `/map`, `/alerts`, `/chat` |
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
| **Tabular ML Algorithm** | **LightGBM** across all 3 models (GDT regressors + binary classifiers) | **(Documented)** Native handling of missing (`NaN`) chemical readings without fabricating untested parameters, fast single-threaded CPU inference (`num_threads=1`), native exact TreeSHAP (`pred_contrib=True`) without a separate SHAP explainer library, and compact `compress=3` `.joblib` bundles (`5.77 MB` total). **(Inferred)** Avoids PyTorch/TensorFlow memory bloat that would blow past the `512 MiB` Render Free RAM ceiling. |
| **Hybrid v2/v3 Domestic Promotion** | Promote only v3 `pH` + `TDS > 500` & `Chloride > 250` isotonic classifiers; keep v2 for 5 targets, persistence for `alkalinity`, empirical `p10–p90` bands | **(Documented in `V3_REVIEW.md`)** Every v3 experiment faced frozen temporal + district-disjoint spatial benchmarks; candidates that worsened MAE, had `ECE > 0.10` (`Hardness` `0.150`), had insufficient calibration positives (`Iron`: 2 rows), or produced `14%–211%` wider conformal bands were rejected rather than shipped for novelty. |
| **Storage & Geospatial Indexing** | **Zstd Parquet** + in-memory `scikit-learn` Haversine `BallTree` | **(Documented)** Offline preprocessing collapses `>600 MB` of raw CSV/GeoJSON files into `2.80 MB` of checked-in serving Parquet files queried in single-digit milliseconds (`11.4 ms` uncached median, `1.97 ms` cached). **(Inferred)** Eliminates any external Postgres/PostGIS database cost or cold-connection latency on free tiers. |
| **Single-Worker Lazy Boot** | `uvicorn --workers 1`, deferred ML/SDK imports, `OPENBLAS_NUM_THREADS=1`, single-threaded PyArrow | **(Documented in `PRODUCTION_REPAIR_REPORT.md` & `render.yaml`)** Keeps Linux cold startup at `170.36 MiB` RSS and concurrent 6-thread cgroup peak at `341.89 MiB`, safely within the `512 MiB` swapless Render Free limit. |
| **Zero-Billing Mapping & Weather** | **Leaflet + OpenStreetMap** tiles + **Open-Meteo / CAMS** + **OpenAQ v3** | **(Documented)** Removes mandatory Google Cloud billing (Maps, Weather, Pollen) and SpaceTimeDB while maintaining pan-India coverage, clear attribution, and explicit disclosure when Indian pollen data is unsupported (`None`). |
| **Strict Free-Tier LLM & Voice Gating** | `LLM_FREE_TIER_CONFIRMED=false` + deterministic grounded chat; browser `speechSynthesis` default + ElevenLabs `/v1/user/subscription` pre-flight check | **(Documented in `PRODUCTION_REPAIR_REPORT.md`)** Prevents accidental paid usage when provider APIs lack billing-tier endpoints (Gemini/Groq) and protects ElevenLabs free credits (`10,000` chars) against permission/quota errors with zero user-facing downtime. |
| **Two-Layer Water Architecture** | Separate Layer 1 statistical forecasts from Layer 2 deterministic BIS IS 10500:2012 rules & explicit `untested_critical_params` | **(Documented in `README.md` & `domestic_water_rules.py`)** Regulatory pass/fail and home-treatment guidance must remain transparent, auditable, and strictly faithful to BIS thresholds even if an ML model falls back to persistence, while preventing users from mistaking missing nitrate/fluoride/microbial data for "safe". |
| **Optional Redis + Circuit Breaker** | Upstash Redis REST (`15s` circuit breaker → in-memory `StateStore`) | **(Documented in `redis_service.py`)** Enables cross-request community reports and presence persistence via atomic Lua scripts when configured, while allowing 100% keyless local operation and resilient degradation during Redis outages. |
