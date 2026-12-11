"""OceanMind AI - FastAPI application (API + static frontend)."""
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timedelta
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import func

from . import config, analytics, forecast as fc, copilot
from .db import (init_db, get_db, SessionLocal, Profile, Measurement, ArgoFloat, Anomaly, MonitoringRegion, Alert,
                 IngestionLog, ForecastRun, utcnow)
from .ingestion import sample, argovis
from .ingestion.store import store_profiles, replace_synthetic_with_argovis

log = logging.getLogger("oceanmind")
logging.basicConfig(level=logging.INFO)
scheduler = None


def seed_sample(db):
    stats = store_profiles(db, sample.generate(), sample.SOURCE)
    for name, b in config.REGIONS.items():
        if name == "Arabian Sea" and not db.query(MonitoringRegion).filter_by(name="Arabian Sea").first():
            db.add(MonitoringRegion(name=name, lat_min=b[0], lat_max=b[1], lon_min=b[2], lon_max=b[3]))
    db.commit()
    analytics.run_monitoring(db)
    return stats


def _scheduled():
    with SessionLocal() as db:
        log.info("Scheduled monitoring run")
        analytics.run_monitoring(db)


@asynccontextmanager
async def lifespan(app):
    global scheduler
    init_db()
    with SessionLocal() as db:
        if config.AUTO_SEED_SAMPLE and db.query(Profile).count() == 0:
            log.info("Empty database -> loading SYNTHETIC sample dataset")
            seed_sample(db)
        replacement = replace_synthetic_with_argovis(db)
        if replacement["synthetic_profiles_removed"]:
            log.info("Removed synthetic sample data after finding Argovis profiles: %s", replacement)
            analytics.run_monitoring(db)
    if config.SCHEDULER_ENABLED:
        try:
            from apscheduler.schedulers.background import BackgroundScheduler
            scheduler = BackgroundScheduler()
            scheduler.add_job(_scheduled, "interval", minutes=config.MONITOR_INTERVAL_MIN, id="monitor")
            scheduler.start()
        except Exception as e:  # scheduler is optional
            log.warning("Scheduler not started: %s", e)
    yield
    if scheduler:
        scheduler.shutdown(wait=False)


app = FastAPI(title="OceanMind AI", version="0.1.0", lifespan=lifespan,
              description="Prototype ocean monitoring, anomaly detection and forecasting API.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def _iso(d):
    return d.isoformat() if d else None


def _anom_row(a):
    return {"id": a.id, "profile_id": a.profile_id, "region": a.region, "parameter": a.parameter, "depth_min": a.depth_min,
            "depth_max": a.depth_max, "lat": a.lat, "lon": a.lon, "obs_time": _iso(a.obs_time), "observed_value": a.observed_value,
            "baseline_value": a.baseline_value, "deviation": a.deviation, "robust_z": a.robust_z, "severity": a.severity,
            "detection_method": a.detection_method, "qc_status": a.qc_status, "status": a.status, "detected_at": _iso(a.detected_at),
            "spatially_consistent": (a.evidence or {}).get("spatially_consistent")}


# ------------------------------- system -------------------------------
@app.get("/api/health", tags=["system"])
def health(db=Depends(get_db)):
    db.query(Profile).first()
    return {"status": "ok", "time": _iso(utcnow())}


@app.get("/api/regions", tags=["data"])
def regions(db=Depends(get_db)):
    out = [{"name": n, "bbox": list(b), "type": "preset"} for n, b in config.REGIONS.items()]
    out += [{"name": r.name, "bbox": [r.lat_min, r.lat_max, r.lon_min, r.lon_max], "type": "monitoring"}
            for r in db.query(MonitoringRegion) if r.name not in config.REGIONS]
    return {"regions": out, "depth_bins": [f"{a}–{b} m" for a, b in config.DEPTH_BINS]}


@app.get("/api/overview", tags=["analytics"])
def overview(db=Depends(get_db)):
    srcs = [s for (s,) in db.query(Profile.source).distinct()]
    last_ing = db.query(func.max(IngestionLog.finished_at)).scalar()
    cov = db.query(func.strftime("%Y-%m", Profile.time), func.count()).group_by(func.strftime("%Y-%m", Profile.time)).all() \
        if config.DATABASE_URL.startswith("sqlite") else []
    latest = []
    sub = db.query(Profile.float_id, func.max(Profile.time).label("t")).group_by(Profile.float_id).subquery()
    for p, w in db.query(Profile, ArgoFloat.wmo_id).join(sub, (Profile.float_id == sub.c.float_id) & (Profile.time == sub.c.t)) \
            .join(ArgoFloat, ArgoFloat.id == Profile.float_id).filter(Profile.qc_status != "invalid").all():
        latest.append({"profile_id": p.id, "wmo": w, "lat": p.lat, "lon": p.lon, "time": _iso(p.time)})
    qc = dict(db.query(Measurement.temperature_status, func.count()).group_by(Measurement.temperature_status).all())
    return {"profiles": db.query(Profile).count(), "valid_profiles": db.query(Profile).filter(Profile.qc_status != "invalid").count(),
            "valid_temperature_observations": qc.get("valid", 0), "temperature_qc": qc,
            "anomalies": db.query(Anomaly).count(), "open_alerts": db.query(Alert).filter(Alert.status == "open").count(),
            "monitored_regions": db.query(MonitoringRegion).filter(MonitoringRegion.enabled == True).count(),  # noqa: E712
            "floats": db.query(ArgoFloat).count(), "last_ingestion": _iso(last_ing), "sources": srcs,
            "synthetic_data": any(s.startswith("SYNTHETIC") for s in srcs),
            "coverage": [{"month": m, "profiles": n} for m, n in cov], "latest_positions": latest}


@app.get("/api/data-sources", tags=["system"])
def data_sources(db=Depends(get_db)):
    logs = db.query(IngestionLog).order_by(IngestionLog.id.desc()).limit(10).all()
    return {"sources": [
        {"name": "Argovis API v2", "role": "Primary real-data source (ARGO profiles)", "url": "https://argovis-api.colorado.edu",
         "auth": "Free API key (x-argokey header)", "configured": bool(config.ARGOVIS_API_KEY),
         "status": "configured" if config.ARGOVIS_API_KEY else "API key not configured",
         "license_note": "Check Argovis / ARGO data policy for attribution: 'These data were collected and made freely available by the International Argo Program.'"},
        {"name": "SYNTHETIC_SAMPLE", "role": "Offline development/demo data (NOT real observations)", "url": None,
         "auth": None, "status": "available", "license_note": "Generated locally by backend/app/ingestion/sample.py"}],
        "recent_ingestions": [{"source": l.source, "started_at": _iso(l.started_at), "status": l.status, "stats": l.stats, "message": l.message} for l in logs]}


@app.get("/api/model-info", tags=["system"])
def model_info(db=Depends(get_db)):
    return {"qc": {"ranges": {"temperature": [-2.5, 40.0], "salinity": [0, 42]},
                   "suspect_ranges": {"temperature": [-2.0, 35.0], "salinity": [30.0, 40.5]},
                   "argo_flags": "4 → invalid, 3 → suspect, 9 → missing; raw values never modified; suspect excluded from analysis",
                   "profile_checks": ["coordinates", "timestamp", "has levels", "duplicate uid"]},
            "anomaly_detection": {"method": analytics.METHOD, "depth_bins": [f"{a}–{b} m" for a, b in config.DEPTH_BINS],
                                  "default_threshold": 3.5, "severity": "low ≥3.5, moderate ≥5, high ≥7 (|robust z|)",
                                  "min_baseline_samples": 15, "min_scale": config.MIN_SCALE, "baseline": "median/MAD of profile-bin means, same month ±1, history before the evaluation window",
                                  "ml_crosscheck": "IsolationForest (cross-check only)", "score_meaning": "z is a standardised distance, not a probability"},
            "forecasting": {"models": ["persistence", "seasonal_climatology", "linear_trend_seasonal"], "validation": "chronological hold-out (last 6 months)",
                            "metrics": ["MAE", "RMSE"], "min_months": fc.MIN_MONTHS},
            "copilot": {"provider": config.LLM_PROVIDER, "model": config.LLM_MODEL if config.LLM_PROVIDER != "none" else None,
                        "tools": ["get_overview", "get_anomalies", "get_anomaly_evidence", "compare_regions", "search_profiles", "generate_forecast"],
                        "access": "read-only whitelisted tools; no LLM-generated SQL"},
            "known_limitations": ["Region-wide (not spatially resolved) baselines", "Depth-bin means are not depth-weighted",
                                  "Statistical anomalies are not validated ocean events", "Forecasts are short statistical projections",
                                  "Argovis adapter not live-tested in the build sandbox", "No authentication / multi-user support yet"]}


# ------------------------------- ingestion / data -------------------------------
class IngestReq(BaseModel):
    source: str = Field("sample", pattern="^(sample|argovis)$")
    region: str = "Arabian Sea"
    days: int = Field(90, ge=1, le=730)


@app.post("/api/ingest", tags=["data"])
def ingest(req: IngestReq, db=Depends(get_db)):
    if req.source == "sample":
        return {"source": "SYNTHETIC_SAMPLE", "stats": seed_sample(db)}
    bbox = analytics.resolve_region(db, req.region)
    if not bbox:
        raise HTTPException(404, "unknown region")
    try:
        end = utcnow()
        profs = argovis.fetch(bbox, end - timedelta(days=req.days), end)
        stats = store_profiles(db, profs, "argovis")
        replacement = replace_synthetic_with_argovis(db)
        if replacement["synthetic_profiles_removed"]:
            analytics.run_monitoring(db)
        return {"source": "argovis", "stats": stats, "replacement": replacement}
    except Exception as e:
        raise HTTPException(502, f"Argovis ingestion failed: {e}")


@app.get("/api/profiles", tags=["data"])
def profiles(region: Optional[str] = None, start: Optional[datetime] = None, end: Optional[datetime] = None,
             days: Optional[int] = None, limit: int = Query(500, le=5000), offset: int = 0, db=Depends(get_db)):
    q = db.query(Profile, ArgoFloat.wmo_id).join(ArgoFloat, ArgoFloat.id == Profile.float_id)
    if region:
        b = analytics.resolve_region(db, region)
        if not b:
            raise HTTPException(404, "unknown region")
        q = q.filter(Profile.lat.between(b[0], b[1]), Profile.lon.between(b[2], b[3]))
    if days:
        ref = db.query(func.max(Profile.time)).scalar()
        if ref:
            start = ref - timedelta(days=days)
    if start: q = q.filter(Profile.time >= start)
    if end: q = q.filter(Profile.time <= end)
    total = q.count()
    flagged = {p for (p,) in db.query(Anomaly.profile_id).distinct()}
    rows = q.order_by(Profile.time.desc()).offset(offset).limit(limit).all()
    return {"total": total, "items": [{"id": p.id, "wmo": w, "cycle": p.cycle, "lat": p.lat, "lon": p.lon, "time": _iso(p.time),
                                       "source": p.source, "qc_status": p.qc_status, "has_anomaly": p.id in flagged} for p, w in rows]}


@app.get("/api/profiles/{pid}", tags=["data"])
def profile(pid: int, db=Depends(get_db)):
    p = db.get(Profile, pid)
    if not p:
        raise HTTPException(404, "profile not found")
    ms = db.query(Measurement).filter(Measurement.profile_id == pid).order_by(Measurement.pressure).all()
    f = db.get(ArgoFloat, p.float_id)
    return {"id": p.id, "uid": p.uid, "wmo": f.wmo_id if f else None, "cycle": p.cycle, "lat": p.lat, "lon": p.lon, "time": _iso(p.time),
            "source": p.source, "qc_status": p.qc_status, "qc_reason": p.qc_reason,
            "levels": [{"pressure": m.pressure, "depth": m.depth, "temperature": m.temperature, "salinity": m.salinity,
                        "temperature_status": m.temperature_status, "salinity_status": m.salinity_status, "qc_reason": m.qc_reason} for m in ms],
            "anomalies": [_anom_row(a) for a in db.query(Anomaly).filter(Anomaly.profile_id == pid)]}


@app.get("/api/floats", tags=["data"])
def floats(db=Depends(get_db)):
    rows = db.query(ArgoFloat.wmo_id, func.count(Profile.id), func.max(Profile.time)).join(Profile, Profile.float_id == ArgoFloat.id) \
        .group_by(ArgoFloat.wmo_id).all()
    return {"items": [{"wmo": w, "profiles": n, "last_seen": _iso(t)} for w, n, t in rows]}


@app.get("/api/qc/summary", tags=["data"])
def qc_summary(db=Depends(get_db)):
    def cnt(col): return dict(db.query(col, func.count()).group_by(col).all())
    reasons = db.query(Measurement.qc_reason, func.count()).filter(Measurement.qc_reason.isnot(None)).group_by(Measurement.qc_reason) \
        .order_by(func.count().desc()).limit(12).all()
    return {"profile_status": cnt(Profile.qc_status), "temperature_status": cnt(Measurement.temperature_status),
            "salinity_status": cnt(Measurement.salinity_status), "top_reasons": [{"reason": r, "count": c} for r, c in reasons],
            "invalid_profiles": [{"id": p.id, "uid": p.uid, "reason": p.qc_reason} for p in db.query(Profile).filter(Profile.qc_status == "invalid").limit(20)]}


# ------------------------------- analytics -------------------------------
class RunReq(BaseModel):
    region: str = "Arabian Sea"
    parameter: str = Field("temperature", pattern="^(temperature|salinity)$")
    window_days: int = Field(30, ge=7, le=365)
    z_threshold: float = Field(3.5, ge=2.0, le=10.0)
    min_samples: int = Field(15, ge=5, le=500)


@app.post("/api/analytics/anomalies/run", tags=["analytics"])
def run_detection(req: RunReq, db=Depends(get_db)):
    bbox = analytics.resolve_region(db, req.region)
    if not bbox:
        raise HTTPException(404, "unknown region")
    return analytics.detect(db, req.region, bbox, req.parameter, req.window_days, req.z_threshold, req.min_samples)


@app.get("/api/analytics/baseline", tags=["analytics"])
def baseline(region: str = "Arabian Sea", parameter: str = "temperature", month: int = Query(1, ge=1, le=12), db=Depends(get_db)):
    bbox = analytics.resolve_region(db, region)
    if not bbox:
        raise HTTPException(404, "unknown region")
    df = analytics.load_bins(db, bbox, parameter)
    if df.empty:
        return {"rows": []}
    bt = analytics.baseline_table(df, parameter, 15)
    bt = bt[bt.month == month]
    return {"region": region, "parameter": parameter, "month": month, "period": f"{df.time.min():%Y-%m-%d} to {df.time.max():%Y-%m-%d}",
            "rows": [{**r, "label": analytics.bin_label(int(r["bin"]))} for r in bt.to_dict("records")]}


@app.get("/api/anomalies", tags=["analytics"])
def anomalies(region: Optional[str] = None, severity: Optional[str] = None, parameter: Optional[str] = None,
              limit: int = Query(100, le=1000), offset: int = 0, db=Depends(get_db)):
    q = db.query(Anomaly)
    if region: q = q.filter(Anomaly.region == region)
    if severity: q = q.filter(Anomaly.severity == severity)
    if parameter: q = q.filter(Anomaly.parameter == parameter)
    total = q.count()
    rows = q.order_by(Anomaly.obs_time.desc(), func.abs(Anomaly.robust_z).desc()).offset(offset).limit(limit).all()
    return {"total": total, "items": [_anom_row(a) for a in rows]}


@app.get("/api/anomalies/{aid}", tags=["analytics"])
def anomaly(aid: int, db=Depends(get_db)):
    a = db.get(Anomaly, aid)
    if not a:
        raise HTTPException(404, "anomaly not found")
    return {**_anom_row(a), "explanation": a.explanation, "uncertainty": a.uncertainty, "evidence": a.evidence,
            "comparison": analytics.compare_profile(db, a), "profile": profile(a.profile_id, db)}


@app.get("/api/anomalies/{aid}/evidence", tags=["analytics"])
def anomaly_evidence(aid: int, db=Depends(get_db)):
    a = db.get(Anomaly, aid)
    if not a:
        raise HTTPException(404, "anomaly not found")
    return a.evidence


# ------------------------------- forecast -------------------------------
class ForecastReq(BaseModel):
    region: str = "Arabian Sea"
    parameter: str = Field("temperature", pattern="^(temperature|salinity)$")
    depth_bin: int = Field(1, ge=0, le=len(config.DEPTH_BINS) - 1)
    horizon: int = Field(6, ge=1, le=12)


@app.post("/api/forecast", tags=["forecasting"])
def forecast(req: ForecastReq, db=Depends(get_db)):
    bbox = analytics.resolve_region(db, req.region)
    if not bbox:
        raise HTTPException(404, "unknown region")
    res = fc.run(db, req.region, bbox, req.parameter, req.depth_bin, req.horizon)
    row = ForecastRun(region=req.region, parameter=req.parameter, model_name=res.get("best_model"), result=res)
    db.add(row); db.commit()
    return {"id": row.id, **res}


@app.get("/api/forecast/{fid}", tags=["forecasting"])
def get_forecast(fid: int, db=Depends(get_db)):
    r = db.get(ForecastRun, fid)
    if not r:
        raise HTTPException(404, "forecast not found")
    return {"id": r.id, "created_at": _iso(r.created_at), **r.result}


# ------------------------------- monitoring -------------------------------
class RegionReq(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    lat_min: float = Field(ge=-90, le=90); lat_max: float = Field(ge=-90, le=90)
    lon_min: float = Field(ge=-180, le=180); lon_max: float = Field(ge=-180, le=180)
    parameters: list[str] = ["temperature"]
    frequency_min: int = Field(60, ge=5)


class RegionPatch(BaseModel):
    enabled: Optional[bool] = None
    frequency_min: Optional[int] = Field(None, ge=5)


def _mr(r):
    return {"id": r.id, "name": r.name, "bbox": [r.lat_min, r.lat_max, r.lon_min, r.lon_max], "parameters": r.parameters,
            "frequency_min": r.frequency_min, "enabled": r.enabled, "last_run": _iso(r.last_run), "created_at": _iso(r.created_at)}


@app.post("/api/monitoring-regions", tags=["monitoring"], status_code=201)
def create_region(req: RegionReq, db=Depends(get_db)):
    if req.lat_min >= req.lat_max or req.lon_min >= req.lon_max:
        raise HTTPException(422, "min must be smaller than max for latitude and longitude")
    if any(p not in ("temperature", "salinity") for p in req.parameters):
        raise HTTPException(422, "parameters must be temperature and/or salinity")
    if db.query(MonitoringRegion).filter_by(name=req.name).first():
        raise HTTPException(409, "a region with this name already exists")
    r = MonitoringRegion(**req.model_dump())
    db.add(r); db.commit()
    return _mr(r)


@app.get("/api/monitoring-regions", tags=["monitoring"])
def list_regions(db=Depends(get_db)):
    return {"items": [_mr(r) for r in db.query(MonitoringRegion).order_by(MonitoringRegion.id)]}


@app.patch("/api/monitoring-regions/{rid}", tags=["monitoring"])
def patch_region(rid: int, req: RegionPatch, db=Depends(get_db)):
    r = db.get(MonitoringRegion, rid)
    if not r:
        raise HTTPException(404, "region not found")
    for k, v in req.model_dump(exclude_none=True).items():
        setattr(r, k, v)
    db.commit()
    return _mr(r)


@app.post("/api/monitoring-regions/{rid}/run", tags=["monitoring"])
def run_region(rid: int, db=Depends(get_db)):
    r = db.get(MonitoringRegion, rid)
    if not r:
        raise HTTPException(404, "region not found")
    return {"results": analytics.run_monitoring(db, r)}


@app.get("/api/alerts", tags=["monitoring"])
def alerts(status: Optional[str] = None, limit: int = Query(100, le=500), db=Depends(get_db)):
    q = db.query(Alert, Anomaly, MonitoringRegion).join(Anomaly, Anomaly.id == Alert.anomaly_id) \
        .join(MonitoringRegion, MonitoringRegion.id == Alert.monitoring_region_id)
    if status: q = q.filter(Alert.status == status)
    rows = q.order_by(Alert.created_at.desc(), Alert.id.desc()).limit(limit).all()
    return {"total": q.count(), "items": [{"id": al.id, "anomaly_id": an.id, "region": mr.name, "severity": al.severity, "status": al.status,
                                          "created_at": _iso(al.created_at), "acknowledged_at": _iso(al.acknowledged_at),
                                          "summary": f"{an.parameter} {an.deviation:+.2f} vs baseline at {an.depth_min:.0f}–{an.depth_max:.0f} m",
                                          "obs_time": _iso(an.obs_time)} for al, an, mr in rows]}


@app.post("/api/alerts/{aid}/ack", tags=["monitoring"])
def ack_alert(aid: int, db=Depends(get_db)):
    a = db.get(Alert, aid)
    if not a:
        raise HTTPException(404, "alert not found")
    a.status, a.acknowledged_at = "acknowledged", utcnow()
    db.commit()
    return {"id": a.id, "status": a.status}


# ------------------------------- copilot -------------------------------
class ChatReq(BaseModel):
    message: str = Field(min_length=2, max_length=1000)


@app.post("/api/copilot/chat", tags=["copilot"])
def chat(req: ChatReq, db=Depends(get_db)):
    return copilot.answer(db, req.message)


@app.get("/api/copilot/suggestions", tags=["copilot"])
def suggestions():
    return {"items": copilot.SUGGESTIONS}


# ------------------------------- frontend -------------------------------
if config.FRONTEND_DIR.exists():
    app.mount("/", StaticFiles(directory=str(config.FRONTEND_DIR), html=True), name="frontend")
