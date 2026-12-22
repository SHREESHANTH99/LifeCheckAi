# LifeCheck AI

LifeCheck AI is an environmental risk dashboard for Indian cities. Its domestic borewell engine estimates regional groundwater conditions for drinking, bathing, laundry, and appliances. The other views cover outdoor conditions, air quality, maps, alerts, and a grounded chat assistant.

**Stack** Next.js 16, FastAPI, LightGBM, Parquet, Leaflet/OpenStreetMap, and optional Upstash Redis.  
**Live App** [life-check-ai.vercel.app](https://life-check-ai.vercel.app) · Pure-black (`#000000`) dark mode and crisp editorial light mode.

## Interface preview

| Conditions Dashboard (Pure-Black Dark) | Conditions Dashboard (Light) |
| --- | --- |
| ![Conditions Dashboard Dark Mode](docs/previews/dashboard-dark.png) | ![Conditions Dashboard Light Mode](docs/previews/dashboard-light.png) |

| Pan-India Borewell & Domestic Impact | Hazard & Conditions Map |
| --- | --- |
| ![Pan-India Water Quality](docs/previews/water-dark.png) | ![Conditions Map](docs/previews/map-light.png) |

## Architecture

Full source-traced system, data engineering, machine learning, inference, chatbot/voice, deployment, and lineage documentation is maintained under [`docs/architecture/`](docs/architecture/README.md) with 11 editable Mermaid sources (`.mmd`) and theme-compatible vector diagrams (`.svg`).

- **[Architecture Documentation Index](docs/architecture/README.md)** — Index of all 11 diagrams and visual legend.
- **[Consolidated Architecture Reference](docs/architecture/ARCHITECTURE.md)** — Deep technical breakdown covering all 34 API operations, verified datasets & source links, exact LightGBM training/inference gates, verified vs. planned deployment status, and documented vs. inferred design tradeoffs.

| Architecture View | Diagram |
| --- | --- |
| Overall System & End-to-End Request Flow | [System Architecture](docs/architecture/01-overall-system-architecture.svg) · [Request Flow](docs/architecture/02-end-to-end-request-flow.svg) |
| Data Engineering & Complete Lineage | [Data Pipeline](docs/architecture/03-data-engineering-pipeline.svg) · [Dataset-to-Model Lineage](docs/architecture/09-dataset-feature-model-lineage.svg) |
| ML Training Pipelines (3 Separate Models) | [Domestic Borewell v2–v4](docs/architecture/04a-ml-training-domestic-water.svg) · [CPCB Chemical v6](docs/architecture/04b-ml-training-cpcb-water.svg) · [Pan-India PM2.5 Bias v2](docs/architecture/04c-ml-training-aqi-bias.svg) |
| Inference, Water Intelligence, Chat/Voice & Ops | [ML Inference](docs/architecture/05-ml-inference-pipeline.svg) · [Household Water](docs/architecture/06-household-water-intelligence.svg) · [Chat & Voice](docs/architecture/07-chatbot-voice-architecture.svg) · [Deployment & Reliability](docs/architecture/08-deployment-reliability-architecture.svg) |

## Water & Air ML architecture

1. **Offline feature store & context layers (Phases 2–3).** The CGWB pipeline cleaned 108,511 historical samples into `borewell_latest_index.parquet` (20,127 borewells × 94 columns across 31 states/UTs). NAQUIM aquifer polygons matched 20,114 stations (99.935%); 2021–2025 groundwater-level context matched 100% (depletion slopes for 16,914 wells); official IMD 0.25° daily gridded rainfall (2009–2025) achieved 100% coverage; and 26 offline geophysical covariates (Natural Earth Coastline, ISRIC SoilGrids 5 km × 9 soil layers, WorldClim 2.1 SRTM elevation/slope/relief & bioclimatic aridity, IMD climatology, and IN-GRES 2025 extraction stage across 745 districts) were pre-extracted with zero runtime raster overhead. Separate serving Parquets store 3,840 CGWB 2025 Pre-Monsoon 2024 exceedance hotspots (`cgwb_2025_hotspots.parquet`), 1,499 CPCB 2024 river stations (`cpcb_river_latest.parquet`), 6,813 repaired CPCB groundwater records (`cpcb_groundwater_verified_v1.parquet`; 2021 honestly kept quarantined), and 34-state JJM WQMIS rural lab summaries (`jjm_rural_supply_context.parquet`, 6.40M tests + UP E. coli/Total Coliform). [Feature-store builder](lifecheckai/backend/scripts/build_pan_india_water_store.py) · [Geophysical extractor](lifecheckai/backend/scripts/extract_phase3_geophysics.py)
2. **Layer 1 · Forecasting, Screening & Pan-India AQI Bias Correction (Phases 1 & 3).** Domestic Water v4 promotes geophysical LightGBM 1-year models for hardness, TDS, chloride, and sulphate alongside v3 dual-regime pH, v2 iron (≤15 km gate), and persistence alkalinity; upgrades chloride intervals to Mondrian conformal (`-4.53%` narrower than v2 at 82.5% coverage); promotes re-calibrated BIS exceedance classifiers (`TDS > 500`, `Chloride > 250`); and adds Podgorski-style district-disjoint spatial geogenic screening (zero lat/lon) for Uranium, Arsenic, Fluoride, and Nitrate. For air quality, Pan-India PM2.5 Bias Correction v2 (`aqi-pm25-residual-lightgbm-v2`, 24 cities × 22 months = 320,987 hours, 24 features incl. BLH/AOD/dust/SO₂/CO) cuts temporal MAE by 24.6% (`26.04 → 19.62 µg/m³`) and 24-fold leave-one-city-out spatial CV MAE by 14.7% (`25.92 → 22.10 µg/m³`, 21/24 unseen cities improved). [Phase 3 benchmark](lifecheckai/backend/scripts/benchmark_phase3_v4.py) · [AQI bias trainer](lifecheckai/backend/scripts/train_aqi_bias_model.py)
3. **Layer 2 · Deterministic assessment.** BIS IS 10500:2012 (Amendments 1–4) and household-impact rules evaluate current estimates and the one-year outlook. The API lists missing tests in `untested_critical_params` (nitrate, fluoride, E. coli, total coliform) and clearly separates regional geogenic screening, CGWB 2025 hotspots, IN-GRES extraction, and JJM state summaries from household tap tests.

### Domestic borewell forecasting (v2/v3 → Phase 3 v4)

All candidates share the frozen 2022–2025 temporal holdout and 5-fold district-disjoint spatial CV. Negative MAE changes indicate lower error.

| Parameter | Temporal MAE v2 → v4 | Change | Spatial MAE v2 → v4 | Change | Spatial Log-R² | Active forecast |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| Hardness | 135.571 → 133.522 | -1.51% | 144.511 → 141.283 | -2.23% | 0.445 | v4 geophysical |
| TDS | 520.812 → 508.521 | -2.36% | 540.281 → 517.953 | -4.13% | 0.265 | v4 geophysical |
| Chloride | 118.229 → 116.753 | -1.25% | 123.605 → 121.071 | -2.05% | 0.428 | v4 geophysical |
| Sulphate | 64.466 → 63.587 | -1.36% | 64.789 → 63.305 | -2.29% | 0.257 | v4 geophysical |
| pH | 0.308 → 0.305 | -0.79% | 0.325 → 0.320 | -1.54% | 0.039 | v3 dual-regime |
| Iron | 0.209 → 0.214 | +2.04% | 0.229 → 0.242 | +5.50% | -0.122 | v2 within 15 km |
| Alkalinity | 165.534 → 164.604 | -0.56% | 123.283 → 116.714 | -5.33% | 0.318 | Persistence |

### Calibrated BIS exceedance & Podgorski spatial screening (Phase 3)

| Model / Threshold | ROC-AUC (Temp / Spatial) | PR-AUC | ECE (Temp / Spatial) | Decision |
| --- | ---: | ---: | ---: | --- |
| **BIS** TDS > 500 mg/L | 0.813 / 0.712 | 0.824 / 0.774 | 0.042 / 0.042 | Promoted (v4) |
| **BIS** Chloride > 250 mg/L | 0.885 / 0.855 | 0.625 / 0.569 | 0.037 / 0.038 | Promoted (v4) |
| **BIS** Hardness > 200 mg/L | 0.840 / 0.825 | 0.869 / 0.862 | 0.112 / 0.104 | Withheld (`ECE > 0.10`) |
| **Screening** Uranium > 30 µg/L | 0.890 (5-fold District CV) | 0.594 | 0.004 | Promoted (v4) |
| **Screening** Arsenic > 10 µg/L | 0.843 (5-fold District CV) | 0.451 | 0.005 | Promoted (v4) |
| **Screening** Fluoride > 1.5 mg/L | 0.802 (5-fold District CV) | 0.418 | 0.010 | Promoted (v4) |
| **Screening** Nitrate > 45 mg/L | 0.781 (5-fold District CV) | 0.585 | 0.015 | Promoted (v4) |

### Conformal uncertainty intervals (v3 Split-CQR → Phase 3 Mondrian)

| Parameter | Nominal | Holdout coverage | v3 Split-CQR width vs. v2 | Phase 3 Mondrian width vs. v2 | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Chloride | 80% | 82.50% | +211.11% wider | **-4.53% narrower** | Promoted (Mondrian) |
| pH | 80% | 81.41% | +53.63% wider | +4.96% wider | Retained empirical |
| TDS | 80% | 86.94% | +13.88% wider | +43.06% wider | Retained empirical |
| Hardness | 80% | 94.56% | +99.39% wider | +86.05% wider | Retained empirical |

[Phase 3 v4 metrics](lifecheckai/backend/models/domestic_water_v4_metrics.json) · [v2/v3 metrics](lifecheckai/backend/models/domestic_water_metrics.json) · [AQI bias v2 metrics](lifecheckai/backend/models/aqi_bias_metrics.json) · [V3 review and rejected experiments](V3_REVIEW.md)

## Serving footprint

All checked-in Parquet data stores (`4.00 MB`) and ML bundles (`8.50 MB`) stay well within the 512 MiB Render Free worker memory budget (`test_lazy_startup_fits_worker_memory_budget` passes in pytest; see [production repair report](PRODUCTION_REPAIR_REPORT.md)).

| Serving artifact | Size |
| --- | ---: |
| `borewell_latest_index.parquet` (20,127 wells × 94 cols) | 2.67 MB |
| `cpcb_groundwater_verified_v1.parquet` (6,813 rows) | 0.31 MB |
| `cpcb_river_latest.parquet` (1,499 stations) | 0.11 MB |
| `cgwb_2025_hotspots.parquet` (3,840 exceedance wells) | 0.10 MB |
| `ingres_district_extraction.parquet` (745 districts) & `jjm_rural_supply_context.parquet` (34 states) | 0.05 MB |
| `domestic_water_suite.joblib` (v2/v3) & `domestic_water_v4_suite.joblib` (Phase 3) | 5.07 MB + 2.41 MB |
| `water_quality_model.joblib` (CPCB v6) & `aqi_bias_model.joblib` (Pan-India v2) | 0.63 MB + 0.40 MB |

## Independent free-tier deployment

Create a new Render Free web service from the fork using [render.yaml](render.yaml). Use the repository root, Python 3.12.10, a single Uvicorn worker, and `/health`. Set `ALLOWED_ORIGINS` to the exact HTTPS origin of the new Vercel deployment. Keep `AUTO_TRAIN_ON_STARTUP=false` and `ENABLE_SCHEDULER=false`. Expect cold starts after idle periods. [Render Free limitations](https://render.com/docs/free)

On Vercel, set the project root to `lifecheckai/frontend` and set `NEXT_PUBLIC_API_BASE_URL` to the new Render service URL before building. `NEXT_PUBLIC_ENABLE_REMOTE_VOICE=0` uses browser speech when available. The map uses Leaflet and OpenStreetMap tiles. Follow the public tile usage policy and attribution requirements when using the default tile service. [OpenStreetMap tile usage policy](https://operations.osmfoundation.org/policies/tiles/)

Optional backend settings are `OPENAQ_API_KEY`, `NASA_FIRMS_MAP_KEY`, `SACHET_RSS_URL`, and either `UPSTASH_REDIS_REST_URL` plus `UPSTASH_REDIS_REST_TOKEN` or `REDIS_URL`. The API can use CAMS air estimates, serve a clear fire-availability status, and run without Redis. Configure `GEMINI_API_KEY` and `GROQ_API_KEY` with their model settings, and enable `LLM_FREE_TIER_CONFIRMED=true` only after confirming that both configured accounts and models qualify. Remote voice is optional via `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`. Keep all credentials on the backend. Google Maps billing and SpaceTimeDB are unnecessary for this deployment.

## Keyless local setup

Use Python 3.12 and Node.js 22. Start both processes from terminals with provider and Redis credentials unset. Open [the water dashboard](http://127.0.0.1:3100/water) and [FastAPI’s API docs](http://127.0.0.1:8101/docs).

### PowerShell

From the repository root, install and start the API.

```powershell
py -3.12 -m venv lifecheckai/backend/venv
.\lifecheckai\backend\venv\Scripts\python.exe -m pip install -r lifecheckai/backend/requirements.txt pytest
$env:PYTHON_DOTENV_DISABLED = '1'
$env:AUTO_TRAIN_ON_STARTUP = 'false'
$env:ENABLE_SCHEDULER = 'false'
$env:ALLOWED_ORIGINS = 'http://127.0.0.1:3100'
.\lifecheckai\backend\venv\Scripts\python.exe -m uvicorn lifecheckai.backend.app.main:app --host 127.0.0.1 --port 8101
```

In a second terminal, build and serve the frontend.

```powershell
Set-Location lifecheckai/frontend
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8101'
npm ci
npm run build
npm run start -- --hostname 127.0.0.1 --port 3100
```

### Bash

```bash
python3.12 -m venv lifecheckai/backend/venv
./lifecheckai/backend/venv/bin/python -m pip install -r lifecheckai/backend/requirements.txt pytest
export PYTHON_DOTENV_DISABLED=1 AUTO_TRAIN_ON_STARTUP=false ENABLE_SCHEDULER=false
export ALLOWED_ORIGINS=http://127.0.0.1:3100
./lifecheckai/backend/venv/bin/python -m uvicorn lifecheckai.backend.app.main:app --host 127.0.0.1 --port 8101
```

```bash
cd lifecheckai/frontend
export NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8101
npm ci
npm run build
npm run start -- --hostname 127.0.0.1 --port 3100
```

### Verification

Use `curl.exe` in PowerShell or `curl` in Bash to check these paths:

| Path | Expected keyless status |
| --- | ---: |
| `/health` | 200 |
| `/api/water/domestic-impact?lat=28.6139&lon=77.2090` | 200 |
| `/api/water/domestic-impact?lat=51.5074&lon=-0.1278` | 422 |
| `/api/water/domestic-impact?city=XyzNotARealCity999` | 404 |
| `/api/check-safety?city=XyzNotARealCity999` | 404 |

```powershell
# Repository root
curl.exe -i 'http://127.0.0.1:8101/api/water/domestic-impact?lat=28.6139&lon=77.2090'
.\lifecheckai\backend\venv\Scripts\pytest.exe lifecheckai/backend/tests -v
Set-Location lifecheckai/frontend
npx tsc --noEmit
npm test
npm run lint
npm run build
```

```bash
# Repository root
curl -i 'http://127.0.0.1:8101/api/water/domestic-impact?lat=28.6139&lon=77.2090'
./lifecheckai/backend/venv/bin/pytest lifecheckai/backend/tests -v
cd lifecheckai/frontend
npx tsc --noEmit
npm test
npm run lint
npm run build
```

[CI](.github/workflows/ci.yml) runs pytest on Python 3.12 and the TypeScript, Vitest, ESLint, and production build checks on Node.js 22. A checkout contains the serving assets. Raw data and the full training panel stay local. Optional provider variables are listed in the [backend example](lifecheckai/backend/.env.example) and [frontend example](lifecheckai/frontend/.env.example).
