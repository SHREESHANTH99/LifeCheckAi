# LifeCheck AI production repair verification

## Outcome

The local production build served all six pages. Across two live local verification runs (initial 33/34 + ElevenLabs voice follow-up), all 34 API operations have confirmed live local HTTP 200 results. Independent hosted production verification remains unverified: independent Render and Vercel services were not deployed in this run, and existing shared services were left untouched. Historical CPCB records with unresolved source mappings (including Delhi 2021 pH) remain quarantined.

## Repairs and source evidence

- The water pipeline rejects physically invalid measurements, range inconsistencies, and malformed values before aggregation or model inputs. It tracks censored values separately from genuine zeros. The generated Parquet index has 5,149 rows from eight annual inputs. The companion JSON records per-year, per-parameter counts and `build_cpcb_index.py --verify` checks reproducibility.
- The Alipur station 3477 row assigns pH 7.8 and conductivity 2,870. Local Delhi pH values were 7.8 in 2018, 7.3609 in 2020, null in 2021, and 7.3167 in 2022. The official download returned HTML in the local environment. Nationwide original yearly mappings, Delhi 2021, and suspicious small TDS observations could not all be verified from the original tables. The release leaves unresolved values missing where the integrity rules flag them. [CPCB 2018 source table](https://cpcb.nic.in/wqm/2018/NWMP_DATA_2018.pdf#page=12)
- The nearby API and water UI separate coordinate confidence from sample age. State-centroid coordinates do not produce monitoring-station distances. The domestic view identifies historical samples and discloses critical parameters without measured values.
- Only the CPCB water model was retrained. V6 temporal ROC-AUC **0.8418**, PR-AUC **0.7262**, accuracy **0.7833**, station-grouped ROC-AUC **0.8454**. V5 temporal and grouped ROC-AUC were 0.8241 and 0.8663. The lower grouped score warrants caution at unseen stations. Temporal and station-grouped splits and native TreeSHAP contributions were exercised by pytest.
- Leaflet replaces Google Maps. Open-Meteo provides weather and CAMS estimates, with OpenAQ preferred when a fresh local ground reading is available. Location search uses coordinates, PIN and CGWB data, and Open-Meteo. Unsupported Indian pollen coverage is explicit. FIRMS distinguishes empty detections from failed requests. The map retains AQI, selected location, fire, presence, and community report layers.
- The API starts with one worker and lazily loads heavyweight assets. Provider calls have bounded requests and caches. Realtime can work in memory, and optional Redis shares state across requests. SpaceTimeDB was unused by the repository's serving and deployment paths. The private SpaceTimeDB instance was untouched.
- Numerical chat can use grounded deterministic answers. Gemini and Groq inference are gated on explicit free-tier confirmation. DeepSeek is disabled by default. Browser speech is the default where supported. Optional remote voice checks free-tier eligibility where applicable.

## December 22 follow-up

The original [Linux failure](https://github.com/stackSentinel-32/LifeCheckAi/actions/runs/50850245322) yielded 471.6875 MiB. On the same GitHub Ubuntu runner configuration with Python 3.12.16, [the comparison run](https://github.com/stackSentinel-32/LifeCheckAi/actions/runs/50968487195) measured 455.23 MiB via ru_maxrss and 163.64 MiB via /proc/self/status VmHWM in the same child. The former can retain the parent footprint across exec. The test now checks the worker's entire post-exec high-water mark against 420 MiB. It still verifies that startup loads no station stores. Scikit-learn and Gemini imports are deferred, Parquet decoding uses fewer threads, and concurrent cold reads share the CPCB frame. Pandas, NumPy and PyArrow were present at startup.

The 2019 data showed pH-like conductivity with implausible BOD and repeated tiny TDS. In 2020, fluoride often carried values in the hundreds with sparse TDS. In 2021 and 2024 some rows had pH-like temperatures and missing pH, or very low TDS paired with conflicting conductivity or coliform values. The rebuild quarantines suspect column groups including ranges without shifting values into other fields. The [audit](lifecheckai/backend/data/cpcb_groundwater_verified_v1.audit.json) counts each signature separately. These heuristics can withhold unusual valid readings. Original source confirmation remains open. Delhi 2021 pH and TDS were both null in the live trends response.

## Tests and measurements

| Check | Result |
| --- | --- |
| Backend pytest | 139 passed (including 8 new ElevenLabs quota/voice-ID and LLM free-tier gating tests), with two dependency deprecation warnings |
| Frontend Vitest | 32 passed across ten files (including browser speech fallback tests) |
| TypeScript, ESLint, Next.js production build | All passed |
| CPCB index reproducibility | 5,149 rows verified |
| Startup | Local Uvicorn `/health` 200, readiness also passed in TestClient |
| Production HTML | `/`, `/dashboard`, `/water`, `/map`, `/alerts`, `/chat` all 200 |
| Browser interaction and desktop/mobile | Chrome at 1440 and 390 CSS pixels loaded all six pages without horizontal overflow. Verified city search for Gwalior, Leaflet markers and popups, 50 real FIRMS markers and a dated popup, local report submission, chat, browser speech start/stop and historical household water assessments. The final sweep recorded no console errors or failed resources after gating Vercel Analytics on Vercel. |
| Frontend production dependency audit | Zero reported advisories |
| Backend dependency audit | `pip-audit -r lifecheckai/backend/requirements.txt` found zero known vulnerabilities |
| Guardrails | Invalid coordinates 422, unknown location 404, unknown water state 404 |
| Earlier Windows startup working-set peak | Prior 203.6 MiB, current 204.7 MiB |
| Windows first inference working-set peak | Prior 225.8 MiB, current 241.8 MiB |
| Windows concurrent working-set peak | Prior 280.6 MiB, current 307.1 MiB. Twelve mixed calls on six threads all returned 200. |
| Windows total working-set peak | Prior 307.5 MiB, current 332.2 MiB in the 34-route run after integrating the upstream V3 model. Separate Uvicorn HTTP smoke measured 290.6 MiB. The startup regression test enforces 420 MiB. |
| Windows latency | First legacy inference 358 ms in the final TestClient run, versus 420 ms in the earlier run. First domestic HTTP request 968.6 ms, five subsequent HTTP requests 3.4–17.5 ms. |
| Sustained mixed workload | 510 successful water, outdoor, forecast, chat and alert checks in a 30-second six-thread run, after initial warm-up. Median 14.6 ms, p95 174.4 ms, peak 310.8 MiB. Forecast outage responses were expected. |
| Linux startup test | 163.59 MiB worker peak against 420 MiB. The same process reported 456.01 MiB through ru_maxrss. |
| Linux Uvicorn | 170.36 MiB startup RSS, 390.87 MiB after first inference, 474.06 MiB after concurrency, 482.73 MiB peak. |
| Linux cgroup | 341.89 MiB peak charged to a 512 MiB group with swap disabled. Shared pages already charged elsewhere can contribute to RSS. Actual Render usage remains unverified. |

[GitHub Actions run 50969119832](https://github.com/stackSentinel-32/LifeCheckAi/actions/runs/50969119832) passed both jobs at `849bb72`. The Linux workload ran one Uvicorn server with a loopback HTTP client in the same process, issuing 24 requests across six threads after first inference. It covered two domestic locations, historical prediction, trends, nearby stations and PIN lookup. The RSS margin was about 29 MiB. Windows timings below refer to the earlier release probe.

The Windows memory numbers are process working set, not hosted memory commitments. The OpenAPI audit discovers operations from the current schema and isolates all local POST and PUT writes. Provider probes were run separately.

## Local HTTP operations with live feeds

The live Uvicorn run used isolated local write state. It returned 200 for every operation below except remote speech. A live Delhi forecast returned 48 hourly records with non-null temperature and AQI. The safety response and all three SSE routes agreed on AQI 411 during the CAMS run, with completion events. After reusing the TLS context and expanding the OpenAQ station search, all seven city entries used OpenAQ. Delhi chat then matched the observed-station estimate of 350. Provider output changes over time. The 503 voice response counts as unavailable.

| Operation group | 200 | Unavailable | Evidence |
| --- | ---: | ---: | --- |
| Conditions, cities, search, forecast, fires, alerts and history | 9 | 0 | Delhi, coordinates, city list, station provenance and hourly readings |
| Chat, legacy aliases and safety rules | 6 | 0 | Two answers, three completed event streams and rules |
| Realtime | 7 | 0 | Presence, report creation/readback, activity, vote and snapshot |
| Water | 8 | 0 | Domestic, states, stations, prediction, trends, nearby, metrics and analysis |
| Root, health and metrics | 3 | 0 | Service and telemetry responses |
| Speech | 1 | 0 | Confirmed in follow-up live local run after enabling `user_read` + TTS access and fixing default voice ID (`JBFqnCBsd6RMkjVDRZzb`): HTTP 200, 28,464-byte MP3; browser fallback verified on simulated 503 |

## Original isolated fixture and outage checks

The following matrix describes the separate fixture run. PASS on an error path means the outage handling behaved as expected.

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
| OpenAQ | Chandni Chowk, Delhi - IITM reached the safety route. All seven map cities returned OpenAQ in the final check. |
| NASA FIRMS | 50 detections near Delhi after fetching two UTC dates and filtering the last 24 hours. Empty and invalid-key responses were tested separately. |
| NDMA SACHET | Feed reachable and parsed successfully with zero alert items during the probe. |
| Upstash | Two independent StateStore clients shared a unique test key with 58 seconds left at read-back. The probe deleted it. |
| ElevenLabs | Follow-up read-only subscription check returned HTTP 200 (`tier: "free"`, `status: "free"`, 20/10,000 characters used, 9,980 remaining, `can_extend_character_limit: false`). Default voice ID corrected to `JBFqnCBsd6RMkjVDRZzb` in `config.py`. Prior live synthesis returned HTTP 200 (28,464-byte MP3); no additional credits spent. Regression tests cover 401/403 permissions, non-free tier, quota exhaustion, and browser speech fallback. |
| Gemini and Groq | Read-only auth and model metadata discovery returned HTTP 200 (`gemini-4-hydrogen`, `gemini-3.5-flash-lite`, `gemini-3.8-flash-lite-tts`, and Groq `openai/gpt-oss-20b`). Neither API exposes a programmatic billing-tier endpoint to prove free-tier account status without console verification, so no live inference calls were made and `LLM_FREE_TIER_CONFIRMED` remains `false`. Offline gating, mid-stream `reset` fallback, and deterministic grounded chat are verified via pytest. |

## Deployment and handoff

Follow the [independent deployment steps](README.md#independent-free-tier-deployment) for environment names and free-tier settings. Recheck hosted memory and the optional providers on the independent deployment before release. Restore quarantined measurements only when originals establish their units and values.

The repair branch is `fix/production-reliability` and incorporates upstream `main` at `ad29dc6`. The changed-file manifest is available with `git diff --name-status ad29dc6...fix/production-reliability`. [Prepared comparison](https://github.com/SHREESHANTH99/LifeCheckAi/compare/main...stackSentinel-32:fix/production-reliability?expand=1)
