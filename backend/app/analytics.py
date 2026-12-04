"""Baselines + transparent statistical anomaly detection (robust z-score using MAD).

Method (per region, parameter, depth-bin, calendar month +/-1):
  1. Every profile is reduced to one mean value per depth bin (>= 2 valid levels required).
  2. Baseline = median and MAD of those profile-bin values from the *history* (before the evaluation window),
     using observations from the same calendar month +/- 1 month (circular).
  3. robust_z = (value - median) / max(1.4826*MAD, MIN_SCALE).  |z| >= threshold => potential anomaly.
Isolation Forest is run only as a cross-check; it does not create anomaly records.
"""
import math
from datetime import timedelta
import numpy as np
import pandas as pd
from sqlalchemy import select
from sklearn.ensemble import IsolationForest

from . import config
from .db import Profile, Measurement, Anomaly, MonitoringRegion, Alert, utcnow

BINS = config.DEPTH_BINS
METHOD = "robust_z_mad"


def bin_label(i):
    return f"{BINS[i][0]}–{BINS[i][1]} m"


def resolve_region(db, name):
    if name in config.REGIONS:
        return config.REGIONS[name]
    r = db.query(MonitoringRegion).filter(MonitoringRegion.name == name).first()
    if r:
        return (r.lat_min, r.lat_max, r.lon_min, r.lon_max)
    return None


def haversine(lat1, lon1, lat2, lon2):
    p1, p2 = np.radians(lat1), np.radians(lat2)
    a = np.sin((p2 - p1) / 2) ** 2 + np.cos(p1) * np.cos(p2) * np.sin(np.radians(lon2 - lon1) / 2) ** 2
    return 6371.0 * 2 * np.arcsin(np.sqrt(a))


def load_bins(db, bbox, parameter="temperature", include_suspect=False):
    """One row per (profile, depth bin): mean value of valid levels."""
    la0, la1, lo0, lo1 = bbox
    col = getattr(Measurement, parameter)
    scol = getattr(Measurement, f"{parameter}_status")
    ok = ["valid", "suspect"] if include_suspect else ["valid"]
    q = (select(Measurement.profile_id, Profile.time, Profile.lat, Profile.lon, Measurement.depth, col.label("value"))
         .join(Profile, Profile.id == Measurement.profile_id)
         .where(Profile.lat.between(la0, la1), Profile.lon.between(lo0, lo1), Profile.qc_status != "invalid",
                scol.in_(ok), col.isnot(None), Measurement.depth.isnot(None), Measurement.depth >= 0))
    df = pd.read_sql(q, db.connection())
    if df.empty:
        return df
    df["time"] = pd.to_datetime(df["time"])
    df["bin"] = pd.cut(df["depth"], [b[0] for b in BINS] + [BINS[-1][1]], right=False, labels=False)
    df = df.dropna(subset=["bin"])
    df["bin"] = df["bin"].astype(int)
    g = df.groupby(["profile_id", "bin"]).agg(value=("value", "mean"), n_levels=("value", "size"),
                                              time=("time", "first"), lat=("lat", "first"), lon=("lon", "first")).reset_index()
    g = g[g.n_levels >= 2].copy()
    g["month"] = g["time"].dt.month
    return g


def baseline_table(hist, parameter, min_samples):
    rows = []
    ms = config.MIN_SCALE[parameter]
    for m in range(1, 13):
        d = (hist["month"] - m).abs()
        sel = hist[np.minimum(d, 12 - d) <= 1]
        for b, g in sel.groupby("bin"):
            v = g["value"].values
            med = float(np.median(v)); mad = float(np.median(np.abs(v - med)))
            rows.append({"bin": int(b), "month": m, "median": med, "mad": mad, "scale": max(1.4826 * mad, ms),
                         "mean": float(v.mean()), "std": float(v.std()), "n": int(len(v)), "usable": len(v) >= min_samples})
    return pd.DataFrame(rows, columns=["bin", "month", "median", "mad", "scale", "mean", "std", "n", "usable"])


def severity(z):
    a = abs(z)
    return "high" if a >= 7 else "moderate" if a >= 5 else "low"


def detect(db, region_name, bbox, parameter="temperature", window_days=30, z_threshold=3.5,
           min_samples=15, include_suspect=False):
    unit = config.UNITS[parameter]
    df = load_bins(db, bbox, parameter, include_suspect)
    if df.empty:
        return {"status": "no_data", "message": "No valid observations in this region.", "new_anomalies": 0}
    ref = df["time"].max()
    wstart = ref - timedelta(days=window_days)
    hist, cur = df[df.time < wstart], df[df.time >= wstart]
    bt = baseline_table(hist, parameter, min_samples) if len(hist) else pd.DataFrame()
    if bt.empty or not bt["usable"].any():
        return {"status": "insufficient_baseline", "message": f"Fewer than {min_samples} historical samples per bin/month; "
                "cannot build a trustworthy baseline.", "new_anomalies": 0, "history_rows": int(len(hist))}
    df = df.merge(bt, on=["bin", "month"], how="left")
    df["z"] = (df["value"] - df["median"]) / df["scale"]
    df.loc[~df["usable"].fillna(False).astype(bool), "z"] = np.nan
    cur = df[df.time >= wstart]
    flagged = cur[cur["z"].abs() >= z_threshold]
    hist_start, hist_end = hist["time"].min(), hist["time"].max()
    period = f"{hist_start:%Y-%m-%d} to {hist_end:%Y-%m-%d}"
    existing = {(a.profile_id, a.depth_min, a.depth_max) for a in
                db.query(Anomaly).filter(Anomaly.parameter == parameter, Anomaly.detection_method == METHOD)}
    new = []
    for _, r in flagged.iterrows():
        lo, hi = BINS[int(r["bin"])]
        if (int(r["profile_id"]), float(lo), float(hi)) in existing:
            continue
        cand = df[(df["bin"] == r["bin"]) & (df["profile_id"] != r["profile_id"]) &
                  ((df["time"] - r["time"]).abs() <= timedelta(days=15))].copy()
        cand["dist"] = haversine(r["lat"], r["lon"], cand["lat"].values, cand["lon"].values)
        cand = cand[cand["dist"] <= 300].sort_values("dist").head(15)
        nb = [{"profile_id": int(c.profile_id), "distance_km": round(float(c.dist), 1),
               "days_apart": round(float((c.time - r["time"]).total_seconds() / 86400), 1),
               "lat": round(float(c.lat), 3), "lon": round(float(c.lon), 3), "value": round(float(c.value), 3),
               "z": None if pd.isna(c.z) else round(float(c.z), 2)} for c in cand.itertuples()]
        n_flag = sum(1 for x in nb if x["z"] is not None and abs(x["z"]) >= z_threshold)
        dev = float(r["value"] - r["median"])
        consistent = n_flag >= 1
        expl = (f"Potential {parameter} anomaly: the mean {parameter} at {lo}–{hi} m was {r['value']:.2f} {unit}, "
                f"{dev:+.2f} {unit} from the historical median of {r['median']:.2f} {unit} "
                f"(robust z = {r['z']:.1f}; baseline n = {int(r['n'])}, same calendar month ±1, {period}). "
                + (f"{n_flag} of {len(nb)} nearby profile(s) (≤300 km, ±15 days) are also beyond the threshold, so the signal is "
                   f"spatially consistent." if consistent else
                   f"{len(nb)} nearby profile(s) were examined and none exceeds the threshold, so this may be an isolated "
                   f"observation (instrument, eddy or local effect)." if nb else
                   "No nearby profiles were available to confirm it, so it is unverified."))
        ev = {"bbox": list(bbox), "window_start": wstart.isoformat(), "window_days": window_days, "z_threshold": z_threshold,
              "baseline": {"median": r["median"], "mad": r["mad"], "scale": r["scale"], "mean": r["mean"], "std": r["std"],
                           "n": int(r["n"]), "period": period, "month": int(r["month"]), "months_window": "month ±1"},
              "n_levels": int(r["n_levels"]), "neighbors": nb, "neighbors_flagged": n_flag,
              "spatially_consistent": consistent,
              "limitations": ["Region-wide baseline ignores spatial gradients inside the region.",
                              "Depth-bin mean is not depth-weighted.",
                              "A statistical outlier is not proof of a real ocean event; it needs expert validation."]}
        a = Anomaly(profile_id=int(r["profile_id"]), region=region_name, parameter=parameter, depth_min=float(lo),
                    depth_max=float(hi), lat=float(r["lat"]), lon=float(r["lon"]), obs_time=r["time"].to_pydatetime(),
                    observed_value=float(r["value"]), baseline_value=float(r["median"]), deviation=dev,
                    robust_z=float(r["z"]), severity=severity(r["z"]), detection_method=METHOD,
                    uncertainty=f"Robust scale {r['scale']:.2f} {unit} from {int(r['n'])} baseline samples; z is a "
                                f"standardised distance, NOT a probability.",
                    qc_status="valid", explanation=expl, evidence=ev)
        db.add(a); new.append(a)
    db.commit()
    return {"status": "ok", "region": region_name, "parameter": parameter, "reference_time": ref.isoformat(),
            "window_start": wstart.isoformat(), "baseline_period": period, "profiles_evaluated": int(cur["profile_id"].nunique()),
            "cells_evaluated": int(cur["z"].notna().sum()), "cells_without_baseline": int(cur["z"].isna().sum()),
            "flagged_cells": int(len(flagged)), "new_anomalies": len(new), "new_anomaly_ids": [a.id for a in new],
            "ml_crosscheck": _ml_crosscheck(df, wstart, z_threshold)}


def _ml_crosscheck(df, wstart, z_thr):
    wide = df.pivot_table(index="profile_id", columns="bin", values="z").reindex(columns=range(len(BINS)))
    times = df.groupby("profile_id")["time"].first()
    h = wide[times.reindex(wide.index) < wstart].fillna(0)
    c = wide[times.reindex(wide.index) >= wstart].fillna(0)
    if len(h) < 50 or c.empty:
        return {"status": "skipped", "reason": "need >= 50 historical profiles"}
    iso = IsolationForest(n_estimators=200, contamination=0.02, random_state=0).fit(h)
    ml = set(c.index[iso.predict(c) == -1])
    st = set(c.index[(c.abs() >= z_thr).any(axis=1)])
    return {"status": "ok", "isolation_forest_flagged_profiles": len(ml), "statistical_flagged_profiles": len(st),
            "overlap": len(ml & st), "note": "Cross-check only (trained on historical z-scores, contamination=2%)."}


def compare_profile(db, anomaly):
    """Per-depth-bin comparison of the anomaly's profile against the stored baseline."""
    ev = anomaly.evidence
    param = anomaly.parameter
    df = load_bins(db, tuple(ev["bbox"]), param)
    wstart = pd.Timestamp(ev["window_start"])
    bt = baseline_table(df[df.time < wstart], param, 15)
    prof = df[df.profile_id == anomaly.profile_id]
    out = []
    for r in prof.itertuples():
        b = bt[(bt.bin == r.bin) & (bt.month == r.month)]
        if b.empty:
            continue
        b = b.iloc[0]
        out.append({"bin": int(r.bin), "label": bin_label(int(r.bin)), "value": float(r.value), "median": float(b["median"]),
                    "scale": float(b["scale"]), "n": int(b["n"]), "z": float((r.value - b["median"]) / b["scale"])})
    return sorted(out, key=lambda x: x["bin"])


def run_monitoring(db, region=None):
    """Run detection for monitored regions and create (de-duplicated) alerts."""
    q = db.query(MonitoringRegion).filter(MonitoringRegion.enabled == True)  # noqa: E712
    if region is not None:
        q = db.query(MonitoringRegion).filter(MonitoringRegion.id == region.id)
    results = []
    for mr in q.all():
        bbox = (mr.lat_min, mr.lat_max, mr.lon_min, mr.lon_max)
        for param in (mr.parameters or ["temperature"]):
            res = detect(db, mr.name, bbox, param)
            res["monitoring_region"] = mr.name
            results.append(res)
        # alert for every anomaly in this region that has no alert yet (anomaly_id is UNIQUE in alerts)
        have = {a for (a,) in db.query(Alert.anomaly_id)}
        for a in db.query(Anomaly).filter(Anomaly.region == mr.name):
            if a.id not in have:
                db.add(Alert(monitoring_region_id=mr.id, anomaly_id=a.id, severity=a.severity))
        mr.last_run = utcnow()
        db.commit()
    return results
