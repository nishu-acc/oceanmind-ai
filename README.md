# OceanMind AI — prototype v0.1
*Turning ocean data into ocean intelligence.*

An ocean-monitoring prototype: **ARGO profiles → quality control → regional baselines → anomaly detection → evidence → map/profile visualisation → forecast → grounded AI Copilot → alerts.**
Demo scenario: *detect unusual subsurface temperature in the Arabian Sea and explain where, how deep, how severe and why it was flagged.*

> ⚠️ **Read this first.** The app ships with a **clearly labelled SYNTHETIC sample dataset** (a yellow banner appears in the UI) so it runs offline.
> Those numbers are *not* real ocean measurements, and the anomaly in them was injected on purpose to test the pipeline.
> A real-data adapter for Argovis is included (see "Real ARGO data") but **it could not be tested against the live API while building** — you need to run it once with your own free key.

## 1. Run it (5 minutes)

Requirements: **Python 3.10+** and internet in the browser (Leaflet, Plotly and map tiles load from CDNs). No Node.js needed.

```bash
unzip oceanmind-ai.zip && cd oceanmind-ai
python -m venv .venv
source .venv/bin/activate          # Windows:  .venv\Scripts\activate
pip install -r backend/requirements.txt
python run.py
```
Open **http://localhost:8000** (interactive API docs: http://localhost:8000/docs).

On first start the empty database is filled with the sample data and the detector runs automatically (~3 s).
After Argovis profiles are successfully stored, synthetic profiles and their demo anomalies/alerts are removed.
If a database already contains both sources, this cleanup also runs at app startup.
To reset: `python scripts/seed.py`. Docker alternative: `docker compose up --build` (written but not tested).

## 2. What you can do in the UI
| Page | What it does |
|---|---|
| **Dashboard** | KPIs computed from the DB, float map + anomaly markers, recent alerts, monthly coverage |
| **Ocean Explorer** | Filter by region/period, click up to 4 profiles to compare temperature & salinity vs depth, see per-level QC |
| **Anomalies** | Run detection (region, parameter, window, threshold), filter results, open any anomaly |
| **Anomaly details** | Location map with nearby profiles, profile vs baseline per depth bin, evidence table, QC, uncertainty, limitations |
| **Forecasting** | Monthly regional forecast comparing persistence / seasonal climatology / linear-seasonal on a chronological hold-out (MAE, RMSE) — or "unavailable" |
| **AI Copilot** | Plain-language questions; shows the tool it called and links the real anomaly IDs |
| **Monitoring** | Create regions, run now, enable/disable, alert history + acknowledge. A scheduler re-runs every `MONITOR_INTERVAL_MIN` minutes |
| **Transparency** | Data sources, QC rules, method parameters, QC counts, known limitations |

## 3. Real ARGO data
1. Get a free key from Argovis (https://argovis-keygen.colorado.edu) and put it in `.env` (`cp .env.example .env`): `ARGOVIS_API_KEY=...`
2. To skip synthetic seeding before the first import, set `AUTO_SEED_SAMPLE=false` in `.env`. Otherwise, a successful Argovis import automatically removes the synthetic sample records and their demo anomalies/alerts; existing Argovis profiles are preserved.
3. `python scripts/ingest_argovis.py "Arabian Sea" 365` (region, days back), or `POST /api/ingest` with `{"source":"argovis","region":"Arabian Sea","days":365}`.
4. Baselines need history (≥ 15 profile-bin samples per month window) — use ≥ 2 years. If history is too thin the app says so instead of inventing anomalies.

The adapter follows the Argovis v2 docs (`GET /argo`, `startDate/endDate/polygon`, `x-argokey`, `data`/`data_info` arrays). If the live format differs, `backend/app/ingestion/argovis.py` (`parse_profile`, `fetch`) is the single place to fix. Attribution: *"These data were collected and made freely available by the International Argo Program…"*

## 4. AI Copilot & LLM
Works **without any key**: a rule-based router picks from a whitelist of read-only tools (`get_anomalies`, `get_anomaly_evidence`, `compare_regions`, `search_profiles`, `generate_forecast`, `get_overview`) and composes the answer from real results. No LLM-generated SQL exists anywhere.
For fluent LLM phrasing (still limited to tool results by a grounding prompt), set in `.env`:
```
LLM_PROVIDER=anthropic   # or: openai (any OpenAI-compatible endpoint via LLM_BASE_URL)
LLM_API_KEY=...
LLM_MODEL=...
```
Providers live in `backend/app/llm.py` (not tested with live keys). On LLM failure the Copilot falls back to template mode.

## 5. How detection works
1. QC every level (physical ranges, ARGO flags 3/4/9, missing). Raw values are never altered; status + reason are stored; suspect/invalid are excluded from analysis.
2. Reduce each profile to one mean per depth bin (0–50, 50–150, 150–300, 300–600, 600–2000 m).
3. Baseline = **median & MAD** of history for the same region, depth bin and calendar month ±1 (history = everything before the evaluation window, default the last 30 days of data).
4. `robust z = (value − median) / max(1.4826·MAD, min_scale)`; |z| ≥ 3.5 → *potential anomaly* (low/moderate/high at 3.5/5/7).
5. Each anomaly is investigated: nearby profiles (≤300 km, ±15 days, same bin) are scored → "spatially consistent" or "isolated".
6. Isolation Forest runs only as a cross-check and reports overlap.
7. z is a standardised distance — **not** a probability, and not scientific proof.

## 6. Tests
```bash
cd backend && python -m pytest -q      # 17 tests
```
Covers QC rules, de-duplication, detection on injected anomalies (nothing flagged outside the injected cluster), idempotent re-runs, one-alert-per-anomaly, chronological forecast evaluation, Copilot grounding, API errors. At delivery: **17 passed**.

## 7. Layout
```
run.py                      one-command launcher
backend/app/  main.py (API) · db.py (schema) · qc.py · analytics.py · forecast.py · copilot.py · llm.py
              ingestion/{argovis,sample,store}.py · config.py
backend/tests/              pytest suite
frontend/                   index.html · style.css · app.js (no build step; served by FastAPI)
scripts/                    seed.py · ingest_argovis.py
docs/ARCHITECTURE.md        diagram, schema, endpoints
```

## 8. Honest limitations / next steps
- Frontend is **vanilla JS, not React/Vite/TS** (zero build tooling). Pages map 1:1 to the planned React pages. It was exercised under jsdom with map/chart libraries stubbed; it was not viewed in a real browser during development, so expect small visual tweaks.
- SQLite + `create_all` (no Alembic, no PostGIS yet); schema is Postgres-compatible.
- Baselines are region-wide (no spatial gradients); depth-bin means aren't depth-weighted; temperature/salinity only.
- Forecast = short monthly statistical projection with a small hold-out; interval is approximate.
- No auth, open CORS, no rate limiting — don't expose publicly as-is.
- Not an operational early-warning system.

Next: validate Argovis live, spatial grid baselines, Alembic + PostGIS, React port, WMO-grade QC (spikes, density inversion), auth, e-mail/webhook alerts, satellite SST.
