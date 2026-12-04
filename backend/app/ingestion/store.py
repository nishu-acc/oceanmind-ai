"""Normalised-profile storage with QC + de-duplication (shared by every data adapter).

Normalised profile dict:
 {uid, wmo, cycle, time(datetime, naive UTC), lat, lon, source,
  levels: [{pressure, temperature, salinity, pressure_qc, temperature_qc, salinity_qc}]}
"""
from collections import Counter
from sqlalchemy import select
from ..db import ArgoFloat, Profile, Measurement, IngestionLog, Anomaly, Alert, utcnow
from .. import qc


def replace_synthetic_with_argovis(db):
    """Remove demo records only after at least one real Argovis profile is stored."""
    has_argovis = db.query(Profile.id).filter(Profile.source == "argovis").first()
    if not has_argovis:
        return {"synthetic_profiles_removed": 0, "measurements_removed": 0,
                "anomalies_removed": 0, "alerts_removed": 0, "floats_removed": 0}

    synthetic_ids = [profile_id for (profile_id,) in
                     db.query(Profile.id).filter(Profile.source == "SYNTHETIC_SAMPLE").all()]
    if not synthetic_ids:
        return {"synthetic_profiles_removed": 0, "measurements_removed": 0,
                "anomalies_removed": 0, "alerts_removed": 0, "floats_removed": 0}

    try:
        anomaly_ids = select(Anomaly.id).where(Anomaly.profile_id.in_(synthetic_ids))
        stats = {
            "synthetic_profiles_removed": len(synthetic_ids),
            "alerts_removed": db.query(Alert).filter(Alert.anomaly_id.in_(anomaly_ids))
                .delete(synchronize_session=False),
            "anomalies_removed": db.query(Anomaly).filter(Anomaly.profile_id.in_(synthetic_ids))
                .delete(synchronize_session=False),
            "measurements_removed": db.query(Measurement).filter(Measurement.profile_id.in_(synthetic_ids))
                .delete(synchronize_session=False),
        }
        db.query(Profile).filter(Profile.id.in_(synthetic_ids)).delete(synchronize_session=False)

        orphan_float_ids = [float_id for (float_id,) in db.query(ArgoFloat.id)
                            .outerjoin(Profile, Profile.float_id == ArgoFloat.id)
                            .filter(Profile.id.is_(None)).all()]
        stats["floats_removed"] = db.query(ArgoFloat).filter(ArgoFloat.id.in_(orphan_float_ids)) \
            .delete(synchronize_session=False) if orphan_float_ids else 0
        db.commit()
        return stats
    except Exception:
        db.rollback()
        raise


def store_profiles(db, profiles, source):
    log = IngestionLog(source=source, status="running")
    db.add(log); db.commit()
    stats = Counter(received=len(profiles))
    try:
        existing = {u for (u,) in db.query(Profile.uid)}
        floats = {w: i for w, i in db.query(ArgoFloat.wmo_id, ArgoFloat.id)}
        for p in profiles:
            if p["uid"] in existing:
                stats["duplicates_skipped"] += 1
                continue
            existing.add(p["uid"])
            wmo = str(p.get("wmo") or "unknown")
            if wmo not in floats:
                f = ArgoFloat(wmo_id=wmo, platform_type=p.get("platform_type"))
                db.add(f); db.flush(); floats[wmo] = f.id
            status, reason = qc.check_profile(p)
            lon = p.get("lon")
            if isinstance(lon, (int, float)) and lon > 180:
                lon -= 360
            prof = Profile(uid=p["uid"], float_id=floats[wmo], time=p.get("time"), lat=p.get("lat"),
                           lon=lon, cycle=p.get("cycle"), source=source,
                           qc_status=status, qc_reason=reason or None)
            db.add(prof); db.flush()
            if status == "invalid":
                stats["invalid_profiles"] += 1
            rows = []
            for lv in p.get("levels", []):
                r = qc.check_level(lv, p.get("lat"))
                r["profile_id"] = prof.id
                rows.append(r)
                stats[f"temp_{r['temperature_status']}"] += 1
            db.bulk_insert_mappings(Measurement, rows)
            stats["profiles_inserted"] += 1
            stats["levels_inserted"] += len(rows)
        log.status = "ok"
    except Exception as e:  # keep the app stable, record the failure
        db.rollback()
        log = db.merge(log); log.status = "failed"; log.message = str(e)[:500]
        db.commit()
        raise
    log.finished_at = utcnow(); log.stats = dict(stats)
    db.commit()
    return dict(stats)
