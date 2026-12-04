"""SYNTHETIC development dataset. NOT real ocean observations.

Generates ARGO-like profiles for two regions with realistic structure (thermocline, seasonality) plus
*deliberately injected* test cases: a warm subsurface anomaly (Arabian Sea, last 28 days), bad QC flags,
suspect values, an invalid-coordinate profile and a duplicate. Every record has source='SYNTHETIC_SAMPLE'.
"""
import math
from datetime import datetime, timedelta, timezone
import numpy as np

SOURCE = "SYNTHETIC_SAMPLE"
LEVELS = [5, 10, 20, 30, 40, 50, 60, 75, 100, 125, 150, 175, 200, 250, 300, 400, 500, 600, 700, 800, 1000]
CLUSTER = (12.0, 21.0, 58.0, 70.0)  # lat_min, lat_max, lon_min, lon_max where the anomaly is injected
REGION_DEF = {  # name: (bbox, surface salinity, tag)
    "AS": ((6.0, 24.0, 52.0, 76.0), 36.2, "Arabian Sea"),
    "BoB": ((6.0, 21.0, 82.0, 98.0), 33.6, "Bay of Bengal"),
}


def _profile_values(p, doy, lat, sal_surf, off_t, off_s, rng):
    sst = 27.8 + 1.8 * math.cos(2 * math.pi * (doy - 125) / 365) - 0.06 * (lat - 15)
    t = 4.5 + (sst - 4.5) * math.exp(-p / 170) + off_t * math.exp(-p / 400) + rng.normal(0, 0.06)
    s = 34.9 + (sal_surf - 34.9) * math.exp(-p / 120) + off_s * math.exp(-p / 300) + rng.normal(0, 0.02)
    return t, s


def generate(seed=42, years=3, end=None, inject_anomaly=True):
    rng = np.random.default_rng(seed)
    end = end or datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0, second=0, minute=0)
    start = end - timedelta(days=365 * years)
    profiles = []
    for key, (bbox, sal_surf, _) in REGION_DEF.items():
        la0, la1, lo0, lo1 = bbox
        for i in range(12):
            in_cluster = key == "AS" and i < 5
            step = 0.08 if in_cluster else 0.25
            lat = rng.uniform(CLUSTER[0] + 1, CLUSTER[1] - 1) if in_cluster else rng.uniform(la0, la1)
            lon = rng.uniform(CLUSTER[2] + 1, CLUSTER[3] - 1) if in_cluster else rng.uniform(lo0, lo1)
            t = start + timedelta(days=float(rng.uniform(0, 10)))
            cycle = 1
            while t <= end:
                lat = float(np.clip(lat + rng.normal(0, step), CLUSTER[0] if in_cluster else la0, CLUSTER[1] if in_cluster else la1))
                lon = float(np.clip(lon + rng.normal(0, step), CLUSTER[2] if in_cluster else lo0, CLUSTER[3] if in_cluster else lo1))
                off_t, off_s = rng.normal(0, 0.35), rng.normal(0, 0.05)
                injected = (inject_anomaly and key == "AS" and (end - t).days < 28
                            and CLUSTER[0] <= lat <= CLUSTER[1] and CLUSTER[2] <= lon <= CLUSTER[3])
                levels = []
                for p in LEVELS:
                    tt, ss = _profile_values(p, t.timetuple().tm_yday, lat, sal_surf, off_t, off_s, rng)
                    if injected:
                        tt += 3.8 * math.exp(-((p - 100) / 110) ** 2)
                    levels.append({"pressure": float(p), "temperature": round(tt, 3), "salinity": round(ss, 3),
                                   "pressure_qc": "1", "temperature_qc": "1", "salinity_qc": "1"})
                profiles.append({"uid": f"{SOURCE}:{key}{i:02d}_{cycle:03d}", "wmo": f"SYN-{key}-{i:02d}",
                                 "cycle": cycle, "time": t, "lat": round(lat, 3), "lon": round(lon, 3),
                                 "source": SOURCE, "levels": levels, "platform_type": "synthetic float"})
                t += timedelta(days=10, hours=float(rng.normal(0, 3)))
                cycle += 1
    # ---- deliberately messy records (for QC / de-duplication demonstration) ----
    pick = rng.choice(len(profiles), 20, replace=False)
    for j in pick[:6]:   # bad temperature flagged 4
        profiles[j]["levels"][int(rng.integers(3, 15))].update(temperature=99.99, temperature_qc="4")
    for j in pick[6:11]:  # impossible values with no flag
        profiles[j]["levels"][int(rng.integers(3, 15))].update(temperature=-9.0, temperature_qc="1")
    for j in pick[11:16]:  # suspect flag 3
        profiles[j]["levels"][int(rng.integers(3, 15))].update(salinity_qc="3")
    for j in pick[16:18]:  # missing temperature
        profiles[j]["levels"][int(rng.integers(3, 15))].update(temperature=None, temperature_qc="9")
    bad = dict(profiles[pick[18]]); bad.update(uid=f"{SOURCE}:BADCOORD_001", lat=95.0)
    profiles.append(bad)
    profiles.append(dict(profiles[pick[19]]))  # exact duplicate uid -> must be skipped
    return profiles
