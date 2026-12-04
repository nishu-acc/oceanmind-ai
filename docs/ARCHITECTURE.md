# Architecture

```
 Argovis API ─┐                                  ┌─ Scheduler (APScheduler)
 Sample (SYN)─┴► ingestion/* ─► qc.py ─► SQLite/PG ─► analytics.py ─► anomalies ─► alerts
                 (adapters)   (status+reason)   │        baseline (median/MAD) ; IsolationForest cross-check
                                                ├─► forecast.py (chronological hold-out)
                                                └─► copilot.py ─► whitelisted read-only tools ─► (optional) llm.py
 FastAPI (main.py) ── /api/* ── static frontend (Leaflet + Plotly)
```

## Schema (backend/app/db.py)
- floats(id, wmo_id★) 1─* profiles(id, uid★, float_id, time, lat, lon, cycle, source, qc_status, qc_reason)
- profiles 1─* measurements(id, profile_id, pressure, depth, temperature, salinity, *_qc, temperature_status, salinity_status, qc_reason)
- profiles 1─* anomalies(id, profile_id, region, parameter, depth_min/max, lat, lon, obs_time, observed, baseline, deviation, robust_z, severity, method, uncertainty, qc_status, explanation, evidence JSON; unique per profile+param+bin+method)
- monitoring_regions(id, name★, bbox, parameters, frequency_min, enabled, last_run) 1─* alerts(id, anomaly_id★, severity, status, created_at, acknowledged_at)
- ingestion_logs(source, status, stats, message) · forecasts(region, parameter, model_name, result JSON)    (★ unique)

## Endpoints (full list at /docs)
GET /api/overview · /api/profiles · /api/profiles/{id} · /api/floats · /api/qc/summary · /api/regions
POST /api/ingest · POST /api/analytics/anomalies/run · GET /api/analytics/baseline
GET /api/anomalies · /api/anomalies/{id} · /api/anomalies/{id}/evidence
POST /api/forecast · GET /api/forecast/{id}
POST|GET /api/monitoring-regions · PATCH /{id} · POST /{id}/run · GET /api/alerts · POST /api/alerts/{id}/ack
POST /api/copilot/chat · GET /api/copilot/suggestions · GET /api/health · /api/data-sources · /api/model-info

## Extending
- New data source: adapter returns normalised profile dicts (see `ingestion/store.py`), then `store_profiles`.
- New detector: add a function beside `analytics.detect` that writes `Anomaly` rows.
- New LLM provider: add a branch in `llm.complete`.
