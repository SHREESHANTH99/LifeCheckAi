# LifeCheck AI production repair verification

## Outcome

Local API and build acceptance passed. End-to-end production readiness remains unverified. Independent Render and Vercel services were never deployed in this run. The existing shared services were left untouched. Historical CPCB records with unresolved source mappings remain quarantined.

## Repairs and source evidence

- The water pipeline rejects physically invalid measurements, range inconsistencies, and malformed values before aggregation or model inputs. It tracks censored values separately from genuine zeros. The generated Parquet index has 5,149 rows from eight annual inputs. The companion JSON records per-year, per-parameter counts and `build_cpcb_index.py --verify` checks reproducibility.
- The Alipur station 3477 row assigns pH 7.8 and conductivity 2,870. Local Delhi pH values were 7.8 in 2018, 7.3609 in 2020, null in 2021, and 7.3167 in 2022. The official download returned HTML in the local environment. Nationwide original yearly mappings, Delhi 2021, and suspicious small TDS observations could not all be verified from the original tables. The release leaves unresolved values missing where the integrity rules flag them. [CPCB 2018 source table](https://cpcb.nic.in/wqm/2018/NWMP_DATA_2018.pdf#page=12)
- The nearby API and water UI separate coordinate confidence from sample age. State-centroid coordinates do not produce monitoring-station distances. The domestic view identifies historical samples and discloses critical parameters without measured values.
- Only the CPCB water model was retrained. V5 temporal ROC-AUC **0.8241**, PR-AUC **0.7174**, accuracy **0.7750**, station-grouped ROC-AUC **0.8663**. The previous temporal ROC-AUC was **0.8133**. Temporal and station-grouped splits and native TreeSHAP contributions were exercised by pytest.
- Leaflet replaces Google Maps. Open-Meteo provides weather and CAMS estimates, with OpenAQ preferred when a fresh local ground reading is available. Location search uses coordinates, PIN and CGWB data, and Open-Meteo. Unsupported Indian pollen coverage is explicit. FIRMS distinguishes empty detections from failed requests. The map retains AQI, selected location, fire, presence, and community report layers.
- The API starts with one worker and lazily loads heavyweight assets. Provider calls have bounded requests and caches. Realtime can work in memory, and optional Redis shares state across requests. SpaceTimeDB was unused by the repository's serving and deployment paths. The private SpaceTimeDB instance was untouched.
- Numerical chat can use grounded deterministic answers. Gemini and Groq inference are gated on explicit free-tier confirmation. DeepSeek is disabled by default. Browser speech is the default where supported. Optional remote voice checks free-tier eligibility where applicable.

## Tests and measurements

| Check | Result |
| --- | --- |
| Backend pytest | 130 passed, with two dependency deprecation warnings |
| Frontend Vitest | 30 passed across nine files |
| TypeScript, ESLint, Next.js production build | All passed |
| CPCB index reproducibility | 5,149 rows verified |
| Startup | Local Uvicorn `/health` 200, readiness also passed in TestClient |
| Production HTML | `/`, `/dashboard`, `/water`, `/map`, `/alerts`, `/chat` all 200 |
| Browser interaction and desktop/mobile | Native Chrome reached the local app, with successful safety, forecast, and presence requests in server logs. Browser automation stopped before all routes, map layers, or mobile layout could be verified. |
| Frontend production dependency audit | Zero reported advisories |
| Backend dependency audit | `pip-audit -r lifecheckai/backend/requirements.txt` found zero known vulnerabilities |
| Guardrails | Invalid coordinates 422, unknown location 404, unknown water state 404 |
| Windows startup working-set peak | Prior 203.6 MiB, current 204.7 MiB |
| Windows first inference working-set peak | Prior 225.8 MiB, current 241.8 MiB |
| Windows concurrent working-set peak | Prior 280.6 MiB, current 307.1 MiB. Twelve mixed calls on six threads all returned 200. |
| Windows total working-set peak | Prior 307.5 MiB, current 332.2 MiB in the 34-route run after integrating the upstream V3 model. Separate Uvicorn HTTP smoke measured 290.6 MiB. The startup regression test enforces 420 MiB. |
| Windows latency | First legacy inference 358 ms in the final TestClient run, versus 420 ms in the earlier run. First domestic HTTP request 968.6 ms, five subsequent HTTP requests 3.4–17.5 ms. |
| Sustained mixed workload | 510 successful water, outdoor, forecast, chat and alert checks in a 30-second six-thread run, after initial warm-up. Median 14.6 ms, p95 174.4 ms, peak 310.8 MiB. Forecast outage responses were expected. |
| Linux / Render memory | Unverified. The local Docker Linux engine was unavailable. |

The Windows memory numbers are process working set, not hosted memory commitments. The OpenAPI audit discovers operations from the current schema and isolates all local POST and PUT writes. Provider probes were run separately.

## OpenAPI endpoint audit

| Method | Path | Expected behavior | Actual | Result | Limitations |
| --- | --- | --- | --- | --- | --- |
| GET | `/api/check-safety` | Resolve location and report partial conditions | 200, JSON | PASS | Outdoor sources mocked unavailable |
| GET | `/api/check-safety-by-coordinates` | Accept valid India coordinates | 200, JSON | PASS | Outdoor sources mocked unavailable |
| GET | `/api/cities/live` | Return city snapshots | 200, JSON | PASS | Provider availability mocked |
| GET | `/api/cities/aqi` | Return seven independent city entries | 200, seven entries | PASS | No measurements injected |
| GET | `/api/location-suggestions` | Resolve prefix from local gazetteer | 200, JSON | PASS | Remote geocoder mocked unavailable |
| GET | `/api/forecast` | Report unavailable when both forecast sources fail | 502, detail | PASS | Successful merge covered by fixture tests |
| GET | `/api/hazards/fires` | Disclose missing provider key | 200, empty fires and missing_key | PASS | Live configured probe separate |
| GET | `/api/alerts/live` | Return supported alert envelope | 200, JSON | PASS | Empty SACHET feed mocked |
| GET | `/api/history` | Return isolated request history | 200, JSON | PASS | In-memory state |
| GET | `/api/ask` | Return grounded or guarded answer | 200, JSON | PASS | Provider cascade tested with fixtures |
| GET | `/ask` | Preserve legacy answer alias | 200, JSON | PASS | Provider cascade tested with fixtures |
| GET | `/api/ask/stream` | Stream answer events and completion | 200, SSE and done | PASS | Mocked outage and deterministic output |
| GET | `/ask/stream` | Preserve legacy stream alias | 200, SSE and done | PASS | Mocked outage and deterministic output |
| POST | `/api/chat/stream` | Support streaming chat body | 200, SSE and done | PASS | Isolated process |
| GET | `/api/safety-rules` | Expose safety rules | 200, JSON | PASS | BIS and CPCB boundaries independently tested |
| GET | `/realtime/presence` | Return viewer presence envelope | 200, JSON | PASS | In-memory state |
| POST | `/realtime/presence` | Register isolated presence | 200, JSON | PASS | In-memory state |
| POST | `/realtime/crowd-report` | Create an isolated community report | 200, report ID | PASS | In-memory state |
| GET | `/realtime/crowd-reports` | Return community report list | 200, JSON | PASS | In-memory state |
| GET | `/realtime/activity` | Return recent activity | 200, JSON | PASS | In-memory state |
| PUT | `/realtime/crowd-report/{report_id}/upvote` | Upvote the newly created report | 200, exactly one upvote | PASS | In-memory state |
| GET | `/realtime/snapshot` | Return snapshot envelope | 200, JSON | PASS | In-memory state |
| GET | `/api/water/domestic-impact` | Return regional assessment and forecast | 200, JSON | PASS | City, forecast gating and cache specifics covered by pytest |
| GET | `/api/water/states` | List supported water states | 200, JSON | PASS | Checked-in index |
| GET | `/api/water/stations` | Return stations scoped to Delhi | 200, JSON | PASS | Checked-in index |
| GET | `/api/water/predict` | Serve trained water inference | 200, JSON | PASS | SHAP and Stage A override covered by pytest |
| GET | `/api/water/trends` | Exclude invalid historical pH | 200, every pH null or 0–14 | PASS | Delhi 2021 unresolved |
| GET | `/api/water/nearby` | Report distance only when supported | 200, distance null or nonnegative | PASS | Coordinate provenance covered by pytest |
| GET | `/api/water/model-metrics` | Serve model metadata and scores | 200, JSON | PASS | Leakage assertions covered by pytest |
| GET | `/api/water/analyze` | Return historical analysis | 200, JSON | PASS | Checked-in index |
| POST | `/api/voice/speak` | Return clear unavailability without a provider | 503, detail | PASS | Browser fallback separate |
| GET | `/` | Serve API landing metadata | 200, JSON | PASS | Local process |
| GET | `/health` | Serve readiness status | 200, JSON | PASS | Also verified on the Uvicorn socket |
| GET | `/api/health/metrics` | Return health and provider counters | 200, JSON | PASS | Local process |

## Configured provider smoke tests

| Provider | Result |
| --- | --- |
| OpenAQ | A valid Delhi monitoring station returned observations. |
| NASA FIRMS | 40 detections near Delhi during the probe. Empty and invalid-key responses were tested separately. |
| NDMA SACHET | Feed reachable and parsed successfully with zero alert items during the probe. |
| Upstash | PING, isolated expiring value, read-back and cleanup passed. |
| ElevenLabs | Subscription check returned 401. Synthesis was skipped. |
| Gemini and Groq | Prior key authentication and model discovery were reported. The current run used fixture tests for inference because account free-tier eligibility was unconfirmed. |

## Deployment and handoff

Follow the [independent deployment steps](README.md#independent-free-tier-deployment) for environment names and free-tier settings. Recheck hosted memory, desktop and mobile behavior, and the optional providers on the independent deployment before release. Restore quarantined measurements only when originals establish their units and values.

The repair branch is `fix/production-reliability` and incorporates upstream `main` at `ad29dc6`. The changed-file manifest is available with `git diff --name-status ad29dc6...fix/production-reliability`. [Prepared comparison](https://github.com/SHREESHANTH99/LifeCheckAi/compare/main...stackSentinel-32:fix/production-reliability?expand=1)
