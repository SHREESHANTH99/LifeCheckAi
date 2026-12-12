# LifeCheck AI v2.0

LifeCheck AI is an environmental decision-support system for Indian cities. It combines current outdoor conditions, public hazard alerts and groundwater monitoring in a Next.js dashboard and FastAPI service. A grounded assistant explains the available evidence and applies deterministic safety overrides before model-generated responses.

## Architecture

```mermaid
%%{init: {"theme": "neutral"}}%%
flowchart LR
  Web["Next.js 16<br/>Dashboard, water, map, alerts, chat"] -->|"REST and SSE"| API["FastAPI"]
  API --> Outdoor["Outdoor CPCB AQI and forecast"]
  Outdoor --> Air["Google Air Quality<br/>OpenAQ v3 and Open-Meteo"]
  Outdoor --> Weather["Google Weather and Open-Meteo"]
  Outdoor --> Bias["LightGBM PM2.5 residual correction"]
  API --> Alerts["NDMA SACHET and NASA FIRMS"]
  API --> Water["CPCB groundwater and Parquet stations"]
  Water --> Rules["Deterministic BIS IS 10500 assessment"]
  Water --> Risk["LightGBM chemical forecast and SHAP"]
  API --> State["Upstash Redis<br/>In-memory TTL fallback"]
  API --> Guard["Chat grounding and safety rules"]
  Guard --> Providers["Gemini → Groq → DeepSeek → deterministic template"]
```

## Verified benchmarks

| Measure | Verified result | Evaluation |
| --- | ---: | --- |
| Water chemical risk, temporal ROC-AUC | **0.6971** | Groundwater only, 889 station pairs with 2024 outcomes |
| Water chemical risk, temporal PR-AUC | **0.5326** | Average precision, 297 breach outcomes and 592 without a measured breach |
| Water chemical risk, station GroupKFold ROC-AUC | **0.8982** | Mean of five station-disjoint folds |
| Open-Meteo PM2.5, raw → corrected MAE | **46.36 → 37.74 µg/m³** | **18.6% reduction** on a chronological holdout across four cities |
| BIS rule layer, covered breach cases | **0 false negatives in 10 tests** | Deterministic boundary cases for microbiological and chemical violations |
| Backend pytest | **84 passed** | Includes city resolution, provider fallback, and presence privacy |
| Frontend Vitest | **19 passed** | Seven test files including stale city responses, forecast outages, and interrupted chat |

The temporal split trains on 3,017 station pairs with outcome years through 2022, including 2021 to 2022 pairs. The holdout contains only 2024 outcomes. Numeric readings determine the labels. The measured breach rate was 59.46% in the training pairs and 33.41% in the holdout. The station-disjoint split measures generalization to held-out stations, with training observations available across the sampled years.

## Engineering decisions

- **Current potability and future chemical risk answer different questions.** The BIS rules evaluate the latest readings, enforce zero coliform tolerance and surface missing critical tests. LightGBM estimates the likelihood of a measured chemical exceedance at the next observed groundwater station-year. Inputs include current readings, lags, annualized changes and past breach rates computed inside each training fold. LightGBM handles missing numeric values directly. Raw years and explicit missingness indicators are excluded. SHAP explains how individual inputs shift the model’s log-odds.
- **Outdoor risk follows current outdoor exposures.** Live AQI, weather, UV and pollen drive the outdoor score. The historical groundwater baseline is served separately so a water sample cannot change advice about outdoor conditions.
- **Redis makes shared state available across instances.** City snapshots expire after five minutes, presence after 30 seconds, and crowd reports after 24 hours. Vote deduplication uses a session-keyed Redis set. Offline development uses process-local TTL storage.
- **Deployment serves prebuilt assets.** The water model, air bias model and station Parquet load at startup. The Render configuration uses one worker and leaves startup retraining disabled.

## Quickstart

```sh
docker compose up --build
```

Open the [dashboard](http://localhost:3000/dashboard) or the [API docs](http://localhost:8000/docs). Set deployment credentials as environment variables using the [backend example](lifecheckai/backend/.env.example) and [frontend example](lifecheckai/frontend/.env.example). Optional feeds degrade when credentials are absent. Google Maps rendering requires a browser-restricted Google Maps key.

To start a local Redis instance alongside the app, set `REDIS_URL=redis://redis:6379` in the Compose environment and run `docker compose --profile local-redis up --build`. For Upstash, set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` in the backend environment.

### Keyless local review on Windows

Use Python 3.12 and Node.js 22. From the repository root in PowerShell, create the virtual environment if needed and start the API.

```powershell
py -3.12 -m venv lifecheckai/backend/venv
.\lifecheckai\backend\venv\Scripts\python.exe -m pip install -r lifecheckai/backend/requirements.txt pytest
$env:PYTHON_DOTENV_DISABLED = '1'
$env:AUTO_TRAIN_ON_STARTUP = 'false'
$env:ENABLE_SCHEDULER = 'false'
$env:ALLOWED_ORIGINS = 'http://localhost:3100,http://127.0.0.1:3100'
.\lifecheckai\backend\venv\Scripts\python.exe -m uvicorn lifecheckai.backend.app.main:app --host 127.0.0.1 --port 8101
```

In a second PowerShell window from the repository root, build and serve the frontend.

```powershell
Set-Location lifecheckai/frontend
$env:NEXT_PUBLIC_API_BASE_URL = 'http://127.0.0.1:8101'
$env:NEXT_PUBLIC_LIFECHECK_KEYLESS = '1'
npm ci
npm run build
npm run start -- --hostname 127.0.0.1 --port 3100
```

Open [LifeCheck AI](http://127.0.0.1:3100) and [API health](http://127.0.0.1:8101/health). Keyless mode uses the included city catalog and water assets, the public Open-Meteo and official alert feeds when reachable, and a deterministic chat fallback. The map keeps its city list without Google Maps. FIRMS detections require a NASA FIRMS key.

## API endpoints

| Endpoint | Purpose |
| --- | --- |
| `GET /api/check-safety` and `GET /api/check-safety-by-coordinates` | Live conditions and outdoor safety verdict |
| `GET /api/forecast` | Hourly conditions, PM-based AQI and a lower-risk activity window |
| `GET /api/alerts/live` and `GET /api/hazards/fires` | Official alerts and nearby FIRMS detections |
| `GET /api/water/predict` | BIS result, untested parameters, chemical risk and SHAP drivers |
| `GET /api/water/nearby` and `GET /api/water/model-metrics` | Station lookup and evaluation metrics |
| `GET /api/ask` and `POST /api/chat/stream` | Grounded JSON and SSE chat with source attribution |
| `POST /realtime/crowd-report` and `PUT /realtime/crowd-report/{id}/upvote` | Rate-limited reports and session-based voting |
| `GET /api/health/metrics` | Model availability, cache counts and provider usage |
