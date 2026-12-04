"""Quality control. Raw values are never modified; QC only attaches a status and a reason.

Statuses: valid | suspect | invalid | missing
ARGO QC flags: 1 good, 2 probably good, 3 probably bad (-> suspect), 4 bad (-> invalid), 9 missing.
"""
import math
from datetime import datetime, timedelta, timezone

RANGES = {"temperature": (-2.5, 40.0), "salinity": (0.0, 42.0)}      # outside => invalid (physically impossible)
SUSPECT = {"temperature": (-2.0, 35.0), "salinity": (30.0, 40.5)}   # outside => suspect (unusual but possible)


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _flag(f):
    if f is None:
        return None
    s = str(f).strip()
    return s[:1] if s else None


def depth_from_pressure(p, lat):
    """UNESCO 1983 (Saunders & Fofonoff) pressure[dbar] -> depth[m]."""
    p, lat = _num(p), _num(lat)
    if p is None or lat is None:
        return None
    x = math.sin(math.radians(lat)) ** 2
    g = 9.780318 * (1 + (5.2788e-3 + 2.36e-5 * x) * x) + 1.092e-6 * p
    num = (((-1.82e-15 * p + 2.279e-10) * p - 2.2512e-5) * p + 9.72659) * p
    return num / g


def var_status(name, value, flag):
    v = _num(value)
    if v is None:
        return "missing", f"{name}: no value"
    lo, hi = RANGES[name]
    if not lo <= v <= hi:
        return "invalid", f"{name} {v} outside physical range [{lo},{hi}]"
    f = _flag(flag)
    if f == "4":
        return "invalid", f"{name} ARGO QC flag 4 (bad)"
    if f == "9":
        return "missing", f"{name} ARGO QC flag 9 (missing)"
    if f == "3":
        return "suspect", f"{name} ARGO QC flag 3 (probably bad)"
    slo, shi = SUSPECT[name]
    if not slo <= v <= shi:
        return "suspect", f"{name} {v} outside typical range [{slo},{shi}]"
    return "valid", ""


def check_level(lv, lat):
    """Return DB column values for one pressure level."""
    reasons = []
    p = _num(lv.get("pressure"))
    depth = depth_from_pressure(p, lat)
    pf = _flag(lv.get("pressure_qc"))
    if p is None or not -5 <= p <= 6500 or pf == "4":
        ts = ss = "invalid" if p is not None else "missing"
        reasons.append("pressure missing" if p is None else f"pressure {p} invalid or QC-flagged bad")
        depth = None if p is None or not -5 <= p <= 6500 else depth
    else:
        ts, tr = var_status("temperature", lv.get("temperature"), lv.get("temperature_qc"))
        ss, sr = var_status("salinity", lv.get("salinity"), lv.get("salinity_qc"))
        reasons += [r for r in (tr, sr) if r and not r.endswith("no value")]
    return {"pressure": p, "depth": depth, "temperature": _num(lv.get("temperature")),
            "salinity": _num(lv.get("salinity")), "pressure_qc": pf,
            "temperature_qc": _flag(lv.get("temperature_qc")), "salinity_qc": _flag(lv.get("salinity_qc")),
            "temperature_status": ts, "salinity_status": ss, "qc_reason": "; ".join(reasons) or None}


def check_profile(p):
    """Profile-level checks: coordinates and timestamp. Returns (status, reason)."""
    lat, lon, t = _num(p.get("lat")), _num(p.get("lon")), p.get("time")
    if lat is None or lon is None or not (-90 <= lat <= 90) or not (-180 <= lon <= 360):
        return "invalid", f"invalid coordinates ({p.get('lat')}, {p.get('lon')})"
    if not isinstance(t, datetime):
        return "invalid", "missing or unparseable timestamp"
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if t < datetime(1990, 1, 1) or t > now + timedelta(days=1):
        return "invalid", f"timestamp {t.isoformat()} outside plausible range"
    if not p.get("levels"):
        return "invalid", "profile has no pressure levels"
    return "valid", ""
