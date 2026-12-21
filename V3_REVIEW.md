# LifeCheck AI v3 morning review

Branch `feat/v3-ml-optimization` starts at v2 commit `81444fc`. The local preview uses [port 3100](http://127.0.0.1:3100/water) and [port 8101](http://127.0.0.1:8101/docs). The existing app checkout and its service ports were left alone.

## What shipped

- pH is the only promoted v3 point forecast. Its temporal MAE moved from 0.30788 to 0.30544 and spatial MAE from 0.32492 to 0.32000. The model uses a residual forecast when local history is present and a separate spatial forecast when local history is absent.
- TDS > 500 mg/L and chloride > 250 mg/L isotonic classifiers passed the discrimination, calibration and Brier checks. Their probability bars are visible on the water page where the regional evidence is within range. Leh's regional fallback withholds those probabilities.
- Hardness and TDS retain their existing SHAP explanations. Alkalinity retains persistence, iron retains the 15 km measured-history gate, and the water assessment continues to disclose untested nitrate, fluoride and microbiology.
- Guwahati and Gauhati now resolve through an offline city center when providers fail. The preview includes the HTTP-compatible viewer ID fix for the map and chat.

[Seven-target regression benchmark](README.md#forecasting-performance) · [Classifier table](README.md#calibrated-bis-exceedance-probabilities) · [CQR table](README.md#split-conformal-quantile-intervals) · [Full metrics](lifecheckai/backend/models/domestic_water_metrics.json)

## Experiments withheld

- The dual-regime point candidates for hardness, TDS, chloride, sulphate and alkalinity failed at least one v2 MAE comparison. Iron improved temporal and spatial MAE, but its spatial raw R² remained negative. The initial residual run used LightGBM's default intercept. The release benchmark retested residual models from a zero-change starting point.
- The EC-anchored TDS variant improved on the direct spatial model's temporal MAE from 527.04 to 524.82. The same variant raised district CV MAE from 531.28 to 533.22 and its temporal result still exceeded v2's 520.81 MAE.
- Hardness classification missed the 0.10 ECE gate at 0.150 temporal and 0.146 spatial. Iron had 578 measurements but only two positive exceedances in the 2021 calibration slice, so no calibrated iron score was reported.
- All four conformal candidates reached at least 75% coverage and produced wider intervals than v2. The empirical bands remain active.
- Aquifer-prioritized residual smoothing used district-out-of-fold residuals from 2021 and older training data. Its adoption gate required lower spatial MAE and higher log-R² while preserving the main point-model acceptance criteria.

| Residual smoothing | Direct spatial MAE | Corrected spatial MAE | Direct log-R² | Corrected log-R² | Decision |
| --- | ---: | ---: | ---: | ---: | --- |
| Hardness | 145.540 | 169.443 | 0.362 | 0.130 | No joint improvement |
| TDS | 531.279 | 568.778 | 0.206 | 0.026 | No joint improvement |
| Chloride | 123.905 | 143.552 | 0.385 | 0.093 | No joint improvement |
| pH | 0.320 | 0.333 | 0.039 | -0.052 | No joint improvement |
| Iron | 0.187 | 0.173 | -0.122 | -0.108 | Negative spatial raw R² |
| Sulphate | 66.773 | 78.487 | 0.156 | -0.104 | No joint improvement |
| Alkalinity | 185.504 | 185.504 | -12.654 | -12.654 | Only 0–1 eligible residual stations per fold |

The coastal-distance feature remains open. The local boundary files describe administrative areas and contain no dedicated coastline geometry. This run used the existing panel and downloaded no training data.

## Verification

| Check | Result |
| --- | --- |
| Pytest | 124 passed. FastAPI telemetry and Starlette emitted two dependency deprecation warnings. |
| Vitest | 30 passed |
| TypeScript, ESLint and production Next.js build | Passed |
| Frontend on 3100 | HTTP 200 for all six routes. Browser checks confirmed the two water probability bars and seven map AQI badges. |
| Water API on 8101 | HTTP 200 for Delhi, Bengaluru, Jaipur, Gwalior, Ujjain, Gorakhpur, Guwahati and Leh by name and coordinates. PIN 474001 returned 200. Invalid name returned 404. Out-of-India coordinates returned 422. |
| Serving artifacts | Model bundle 5.065127 MB and borewell index 1.656056 MB |
| Windows peak worker working set | 328.594 MiB after startup and repeated live requests. The budget is 420 MiB. |
| Live HTTP, warm with cache miss | Median 11.414 ms, p95 28.722 ms and max 33.364 ms across 72 requests. Each city's median was below 25 ms. |
| Live HTTP, cached | Median 1.973 ms, p95 4.644 ms and max 6.925 ms across 72 requests. Each city's median was below 5 ms. |
| In-process impact | Median 8.953 ms, p95 19.991 ms and max 37.735 ms across 72 calls. |

Both latency medians passed. Individual outliers exceeded both thresholds, and uncached HTTP p95 missed 25 ms. The HTTP probe used one loopback connection and nine distinct coordinate queries near each city, immediately repeated to measure a cache hit. City-name geocoding was checked separately. Hosted memory and latency remain unverified.

The first preview uncovered a keyless Guwahati 404 and slower uncached responses. The offline lookup and direct array features were retested. The alkalinity residual experiment initially failed on an empty calibration split. It completed after the sparse folds were handled, with insufficient residual coverage for adoption. The worktree's first Turbopack build rejected a dependency junction outside its root. A local dependency copy fixed the build.

## Milestone commits

- `db87268748592cc61ed2526db778e6059ff9f9eb` · Causal features, benchmark gates, compatible serving and probability display.
- `ccd77b9b07762062ff0b32bef57c52d7d7273526` · Faster spatial inference, offline Guwahati lookup and HTTP viewer ID compatibility.
- `4aa8bed67e62e597c59359bff04185df499dbeaa` · Validated pH and probability assets with exact metrics.
