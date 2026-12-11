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
| Water chemical risk, temporal ROC-AUC | **0.5620** | Groundwater only, 685 holdout pairs from 2022 to 2024 |
| Water chemical risk, temporal PR-AUC | **0.4820** | Average precision, 245 breach outcomes and 440 without a recorded breach |
| Water chemical risk, station GroupKFold ROC-AUC | **0.9011** | Mean of five station-disjoint folds |
| Open-Meteo PM2.5, raw → corrected MAE | **46.36 → 37.74 µg/m³** | **18.6% reduction** on a chronological holdout across four cities |
| BIS rule layer, covered breach cases | **0 false negatives in 10 tests** | Deterministic boundary cases for microbiological and chemical violations |
| Backend pytest | **79 passed** | Includes 15 guardrail and provider-fallback cases |
| Frontend Vitest | **13 passed** | Four test files, TypeScript and Next.js 16.2.2 production build passed |

The temporal split excludes training labels that extend past 2021. Its lower discrimination is the relevant result for forecasting across years. The station-disjoint split measures generalization to held-out stations, with training observations available across the sampled years.

## Engineering decisions

- **Current potability and future chemical risk answer different questions.** The BIS rules evaluate the latest readings, enforce zero coliform tolerance and surface missing critical tests. LightGBM estimates the likelihood of a recorded chemical exceedance at the next observed groundwater station-year. Unmeasured features stay missing, and station and state historical rates use only earlier records inside each training fold. SHAP explains how individual inputs shift the model’s log-odds.
- **Outdoor risk follows current outdoor exposures.** Live AQI, weather, UV and pollen drive the outdoor score. The historical groundwater baseline is served separately so a water sample cannot change advice about outdoor conditions.
- **Redis makes shared state available across instances.** City snapshots expire after five minutes, presence after 30 seconds, and crowd reports after 24 hours. Vote deduplication uses a session-keyed Redis set. Offline development uses process-local TTL storage.
- **Deployment serves prebuilt assets.** The water model, air bias model and station Parquet load at startup. The Render configuration uses one worker and leaves startup retraining disabled.

## Quickstart

```sh
docker compose up --build
```

Open the [dashboard](http://localhost:3000/dashboard) or the [API docs](http://localhost:8000/docs). Set deployment credentials as environment variables using the [backend example](lifecheckai/backend/.env.example) and [frontend example](lifecheckai/frontend/.env.example). Optional feeds degrade when credentials are absent. Google Maps rendering requires a browser-restricted Google Maps key.

To start a local Redis instance alongside the app, set `REDIS_URL=redis://redis:6379` in the Compose environment and run `docker compose --profile local-redis up --build`. For Upstash, set `UPSTASH_REDIS_REST_URL` and `UPSTASH_REDIS_REST_TOKEN` in the backend environment.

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
