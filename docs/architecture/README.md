# LifeCheck AI — Architecture Documentation Index

This directory contains source-traced system, data engineering, machine learning, inference, chatbot/voice, deployment, and lineage documentation for **LifeCheck AI**.

Every diagram is provided in two synchronized formats:
- **Rendered `.svg`**: Self-contained vector graphics styled for crisp readability in both **GitHub Light** and **GitHub Dark** modes.
- **Editable `.mmd`**: Mermaid source files verified with Mermaid v11 (`mermaid.parse`).

## Consolidated Reference

- [**ARCHITECTURE.md**](./ARCHITECTURE.md) — Complete technical architecture specification covering all 9 architectural domains, verified datasets and source links, exact model hyperparameters and metrics, the 34-operation API inventory, deployment status, and documented vs. inferred engineering decisions.

## Diagram Index (11 Flowcharts)

| # | Architecture Domain | Rendered SVG | Editable Mermaid | Key Source Files Traced |
| :-: | :--- | :--- | :--- | :--- |
| **01** | **Overall System Architecture** | [01-overall-system-architecture.svg](./01-overall-system-architecture.svg) | [01-overall-system-architecture.mmd](./01-overall-system-architecture.mmd) | `app/main.py`, `app/config.py`, `frontend/app/*`, `render.yaml` |
| **02** | **End-to-End Request Flow** | [02-end-to-end-request-flow.svg](./02-end-to-end-request-flow.svg) | [02-end-to-end-request-flow.mmd](./02-end-to-end-request-flow.mmd) | `routes/safety.py`, `routes/water.py`, `routes/chat.py`, `services/maps_service.py` |
| **03** | **Data Engineering Pipeline (Phases 2–3)** | [03-data-engineering-pipeline.svg](./03-data-engineering-pipeline.svg) | [03-data-engineering-pipeline.mmd](./03-data-engineering-pipeline.mmd) | `scripts/build_pan_india_water_store.py`, `scripts/extract_phase3_geophysics.py`, `scripts/build_ingres_and_jjm_context.py`, `scripts/build_cpcb_index.py` |
| **04a** | **ML Training — Domestic Borewell Suite (v2–v4)** | [04a-ml-training-domestic-water.svg](./04a-ml-training-domestic-water.svg) | [04a-ml-training-domestic-water.mmd](./04a-ml-training-domestic-water.mmd) | `scripts/train_domestic_water_models.py`, `scripts/benchmark_phase3_v4.py`, `scripts/package_phase3_v4.py` |
| **04b** | **ML Training — CPCB Chemical Classifier (v6 Repaired)** | [04b-ml-training-cpcb-water.svg](./04b-ml-training-cpcb-water.svg) | [04b-ml-training-cpcb-water.mmd](./04b-ml-training-cpcb-water.mmd) | `app/services/ml_service.py`, `data/cpcb_groundwater_verified_v1.parquet` |
| **04c** | **ML Training — Pan-India PM2.5 Bias Model (v2)** | [04c-ml-training-aqi-bias.svg](./04c-ml-training-aqi-bias.svg) | [04c-ml-training-aqi-bias.mmd](./04c-ml-training-aqi-bias.mmd) | `scripts/train_aqi_bias_model.py`, `app/services/open_meteo_service.py` |
| **05** | **ML Inference Pipeline** | [05-ml-inference-pipeline.svg](./05-ml-inference-pipeline.svg) | [05-ml-inference-pipeline.mmd](./05-ml-inference-pipeline.mmd) | `services/domestic_water_service.py`, `services/domestic_water_v3.py`, `services/ml_service.py`, `services/open_meteo_service.py` |
| **06** | **Household Water Intelligence Pipeline** | [06-household-water-intelligence.svg](./06-household-water-intelligence.svg) | [06-household-water-intelligence.mmd](./06-household-water-intelligence.mmd) | `services/domestic_water_service.py`, `utils/domestic_water_rules.py`, `components/water/DomesticWaterExperience.tsx` |
| **07** | **Chatbot & Voice Architecture** | [07-chatbot-voice-architecture.svg](./07-chatbot-voice-architecture.svg) | [07-chatbot-voice-architecture.mmd](./07-chatbot-voice-architecture.mmd) | `routes/chat.py`, `services/gemini_service.py`, `utils/safety_guard.py`, `app/main.py`, `frontend/lib/voice.ts` |
| **08** | **Deployment & Reliability Architecture** | [08-deployment-reliability-architecture.svg](./08-deployment-reliability-architecture.svg) | [08-deployment-reliability-architecture.mmd](./08-deployment-reliability-architecture.mmd) | `.github/workflows/ci.yml`, `render.yaml`, `scripts/check_worker_memory.py`, `services/redis_service.py` |
| **09** | **Dataset-to-Feature-to-Model Lineage** | [09-dataset-feature-model-lineage.svg](./09-dataset-feature-model-lineage.svg) | [09-dataset-feature-model-lineage.mmd](./09-dataset-feature-model-lineage.mmd) | Full repository cross-reference (datasets → features → models → services → routes → pages) |

## Visual Color & Status Legend

| Visual Style | Meaning |
| :--- | :--- |
| **Solid Blue / Cyan** | Implemented frontend UI, FastAPI routing, and data/feature processing stages |
| **Solid Purple** | Implemented LightGBM training algorithms, serialized `.joblib` models, and inference paths |
| **Solid Green** | Verified serving Parquet datasets, active deterministic outputs, and verified live components |
| **Solid Amber** | Active free-tier external APIs, gating checks, and BIS / CPCB deterministic rule engines |
| **Solid Red** | Safety overrides, quarantined/excluded records, rejected v3 experiments, and error fallbacks |
| **Dashed Gray / Amber** | Planned / unverified hosting (`render.yaml`), gated LLMs (`LLM_FREE_TIER_CONFIRMED=false`), disabled (`DeepSeek`), or removed (`Google Maps`, `SpaceTimeDB`) |

## Related Verification Documents

- [Root README](../../README.md)
- [Production Repair & Verification Report](../../PRODUCTION_REPAIR_REPORT.md)
- [Domestic Water v3 Review & Rejected Experiments](../../V3_REVIEW.md)
- [Render Blueprint](../../render.yaml)
- [GitHub Actions CI Workflow](../../.github/workflows/ci.yml)
