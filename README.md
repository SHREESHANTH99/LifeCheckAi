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
| ML Training Pipelines (3 Separate Models) | [Domestic Borewell v2/v3](docs/architecture/04a-ml-training-domestic-water.svg) · [CPCB Chemical v6](docs/architecture/04b-ml-training-cpcb-water.svg) · [PM2.5 Bias v1](docs/architecture/04c-ml-training-aqi-bias.svg) |
| Inference, Water Intelligence, Chat/Voice & Ops | [ML Inference](docs/architecture/05-ml-inference-pipeline.svg) · [Household Water](docs/architecture/06-household-water-intelligence.svg) · [Chat & Voice](docs/architecture/07-chatbot-voice-architecture.svg) · [Deployment & Reliability](docs/architecture/08-deployment-reliability-architecture.svg) |

## Water architecture

1. **Offline feature store.** The CGWB pipeline cleaned 108,511 historical samples into an index of 20,127 borewells across 31 states and union territories. NAQUIM aquifer polygons matched 20,114 stations in EPSG:7755, approximately 99.935%, including the 5 km edge fallback. All 20,127 stations matched 2021–2025 groundwater-level context through a nearby well or district fallback. Depletion slopes were available for 16,914 stations. The engine keeps 1,499 CPCB 2024 river stations in a separate lookup. [Feature-store builder](lifecheckai/backend/scripts/build_pan_india_water_store.py)
2. **Layer 1 · Forecasting.** The v3 pH forecast models changes from the last monitored reading and uses a district-validated spatial model for localities without station history. The other eligible forecasts retain their v2 models, including the hardness and TDS SHAP drivers. Alkalinity retains persistence and the iron forecast requires measured history within 15 km. Forecast bands use empirical residuals. [Benchmark and trainer](lifecheckai/backend/scripts/benchmark_domestic_water_v3.py)
3. **Layer 2 · Deterministic assessment.** BIS IS 10500:2012 (Amendments 1–4) and household-impact rules evaluate current estimates and the one-year outlook. The API lists missing tests in `untested_critical_params`, including nitrate, fluoride, and E. coli or total coliform. The results describe regional monitoring. Household drinking-water decisions require a sample from the household supply.

### Forecasting performance

The v3 candidate used the frozen v2 2022–2025 holdout and the same five district-disjoint folds. Temporal MAE changes are relative to v2. Negative changes indicate lower error. Skill compares the candidate with persistence. MAE uses the parameter’s original units.

| Parameter | Temporal MAE v2 | Temporal MAE v3 | Change | Skill vs. persistence | Spatial MAE v2 | Spatial MAE v3 | Log-R² temporal / spatial | MdAPE temporal / spatial | Active forecast |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Hardness | 135.571 | 150.141 | +10.75% | +19.63% | 144.511 | 145.540 | 0.316 / 0.362 | 36.1% / 35.7% | v2 |
| TDS | 520.812 | 536.304 | +2.97% | +10.83% | 540.281 | 531.279 | 0.208 / 0.206 | 42.4% / 40.7% | v2 |
| Chloride | 118.229 | 130.236 | +10.16% | +14.86% | 123.605 | 123.905 | 0.269 / 0.385 | 59.4% / 58.4% | v2 |
| pH | 0.308 | 0.305 | -0.79% | +24.02% | 0.325 | 0.320 | 0.125 / 0.039 | 3.0% / 3.2% | v3 residual / spatial |
| Iron | 0.209 | 0.163 | -22.26% | +27.91% | 0.229 | 0.187 | -0.043 / -0.122 | 72.1% / 99.9% | v2 within 15 km |
| Sulphate | 64.466 | 67.257 | +4.33% | +29.03% | 64.789 | 66.773 | 0.156 / 0.156 | 55.3% / 56.4% | v2 |
| Alkalinity | 165.534 | 186.107 | +12.43% | -72.30% | 123.283 | 185.504 | -12.986 / -12.654 | 99.5% / 99.3% | Persistence |

### Calibrated BIS exceedance probabilities

Each score pair is temporal holdout / pooled spatial CV. The water page shows the two classifiers that passed the discrimination, calibration and Brier checks. Their probabilities describe regional monitoring.

| Threshold | ROC-AUC | PR-AUC | Brier score | ECE | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Hardness > 200 mg/L | 0.771 / 0.718 | 0.810 / 0.786 | 0.210 / 0.211 | 0.150 / 0.146 | Withheld by ECE gate |
| TDS > 500 mg/L | 0.723 / 0.686 | 0.757 / 0.755 | 0.226 / 0.230 | 0.089 / 0.054 | Active |
| Chloride > 250 mg/L | 0.801 / 0.785 | 0.483 / 0.451 | 0.112 / 0.114 | 0.086 / 0.053 | Active |
| Iron > 0.3 mg/L | — | — | — | — | Only 2 positive 2021 calibration rows |

### Split-conformal quantile intervals

The quantile models trained through 2020 and calibrated on observations from 2021. Width changes compare against v2’s frozen empirical residual intervals on the same holdout. Negative reductions indicate wider intervals.

| Parameter | Nominal coverage | Holdout coverage | v2 coverage | Width reduction vs. v2 | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Hardness | 80% | 96.16% | 80.01% | -99.39% | Retained empirical band |
| TDS | 80% | 89.66% | 79.99% | -13.88% | Retained empirical band |
| Chloride | 80% | 94.12% | 79.98% | -211.11% | Retained empirical band |
| pH | 80% | 90.43% | 79.99% | -53.63% | Retained empirical band |

[Exact model metrics](lifecheckai/backend/models/domestic_water_metrics.json) · [V3 review and rejected experiments](V3_REVIEW.md)

## Serving footprint

The [production repair report](PRODUCTION_REPAIR_REPORT.md) documents the current endpoint audit and memory measurements. The earlier v3 keyless Windows probe peaked at **328.594 MiB** after startup and eight cities. Its median loopback response was **11.414 ms** for warmed, uncached coordinates and **1.973 ms** for cached repeats.

| Domestic serving artifact | Size |
| --- | ---: |
| `borewell_latest_index.parquet` | 1.656056 MB |
| `cpcb_river_latest.parquet` | 0.107246 MB |
| `domestic_water_suite.joblib` | 5.065127 MB |
| `domestic_water_metrics.json` | 0.071683 MB |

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
