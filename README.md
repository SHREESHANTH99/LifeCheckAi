# LifeCheck AI

LifeCheck AI is an environmental risk dashboard for Indian cities. Its domestic borewell engine estimates regional groundwater conditions for drinking, bathing, laundry, and appliances. The other views cover outdoor conditions, air quality, maps, alerts, and a grounded chat assistant.

**Stack** Next.js 16, FastAPI, LightGBM, Parquet, and optional Redis.

## Water architecture

1. **Offline feature store.** The CGWB pipeline cleaned 108,511 historical samples into an index of 20,127 borewells across 31 states and union territories. NAQUIM aquifer polygons matched 20,114 stations in EPSG:7755, approximately 99.935%, including the 5 km edge fallback. All 20,127 stations matched 2021–2025 groundwater-level context through a nearby well or district fallback. Depletion slopes were available for 16,914 stations. The engine keeps 1,499 CPCB 2024 river stations in a separate lookup. [Feature-store builder](lifecheckai/backend/scripts/build_pan_india_water_store.py)
2. **Layer 1 · Forecasting.** Seven LightGBM targets use prior-year station history, as-of groundwater-level features, and training-only neighbor estimates. Temporal validation trains through 2021 and holds out 2022–2025. Five district-disjoint folds measure transfer to unseen localities. IMD rainfall appears separately as seasonal recharge context. The API serves empirical p10–p90 intervals for eligible forecasts and SHAP drivers for hardness and TDS. Alkalinity uses persistence because its holdout MAE was worse than the persistence baseline. Iron beat temporal persistence but had negative spatial R², so its ML forecast requires measured iron history within 15 km. [Trainer](lifecheckai/backend/scripts/train_domestic_water_models.py)
3. **Layer 2 · Deterministic assessment.** BIS IS 10500:2012 (Amendments 1–4) and household-impact rules evaluate current estimates and the one-year outlook. The API lists missing tests in `untested_critical_params`, including nitrate, fluoride, and E. coli or total coliform. The results describe regional monitoring. Household drinking-water decisions require a sample from the household supply.

### Exact domestic model scores

MAE and RMSE are in each parameter’s original units. Spatial metrics pool the district validation predictions. [Model metrics](lifecheckai/backend/models/domestic_water_metrics.json)

| Parameter | Temporal holdout MAE | Persistence MAE | Spatial CV MAE | Spatial CV RMSE | Spatial CV R² |
| --- | ---: | ---: | ---: | ---: | ---: |
| hardness | 135.57096540458858 | 186.813720703125 | 144.5112561929652 | 279.42223518019256 | 0.1203118051870663 |
| tds | 520.8119554485229 | 601.4346313476562 | 540.2810716931712 | 1206.1997308373666 | 0.028424065677077892 |
| chloride | 118.22879389919778 | 152.96621704101562 | 123.60501559902355 | 376.4493398591988 | 0.09161629511767577 |
| ph | 0.30787731458051315 | 0.4020180404186249 | 0.32492402348957233 | 0.45568395068512185 | 0.023607114453033984 |
| iron | 0.20930751503662917 | 0.22570347785949707 | 0.2292633280140166 | 1.2791598746431767 | -0.018947710889305247 |
| sulphate | 64.4663002335064 | 94.769287109375 | 64.78944961394406 | 265.6659576994931 | 0.06331464354472971 |
| alkalinity | 165.53376381649292 | 108.01600646972656 | 123.28320687234458 | 187.6348779490999 | -0.1774715006879095 |

## Serving footprint

See the [production repair report](PRODUCTION_REPAIR_REPORT.md) for the current endpoint audit, CPCB data audit, and measured memory. The figures below describe the earlier domestic-water release probe.

Render’s Free and Starter web plans provide 512 MB RAM. LifeCheck runs one API worker on Python 3.12 with startup training disabled. The Windows Python 3.12.10 release probe exercised FastAPI startup, the legacy nearby-water route, and domestic forecasts for Delhi, Bengaluru, and Jaipur. It measured **285.367 MiB working set** after warm requests and **291.656 MiB peak** (305,823,744 bytes), against a local acceptance ceiling of 420 MiB. The probe used keyless settings and disabled the scheduler. [Render compute plans](https://render.com/docs/compute-plans)

A separate local TestClient run measured **25.68–29.53 ms** warm median domestic-response latency across four cities. Hosted latency and memory depend on the worker environment and traffic.

| Domestic serving artifact | Size |
| --- | ---: |
| `borewell_latest_index.parquet` | 1.656056 MB |
| `cpcb_river_latest.parquet` | 0.107246 MB |
| `domestic_water_suite.joblib` | 3.739219 MB |
| `domestic_water_metrics.json` | 0.026176 MB |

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
