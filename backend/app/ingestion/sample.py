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
CLUSTER = (12.0, 19.5, 59.5, 69.0)  # lat_min, lat_max, lon_min, lon_max where the anomaly is injected
REGION_DEF = {  # name: (bbox, surface salinity, tag)
    "AS": ((6.0, 24.0, 52.0, 76.0), 36.2, "Arabian Sea"),
    "BoB": ((6.0, 21.0, 82.0, 98.0), 33.6, "Bay of Bengal"),
}
# Offshore ocean polygons (lat, lon) keeping synthetic floats clear of coastlines and major islands.
OCEAN_POLYGONS = {
    "AS": [
        (6.0, 53.0), (10.5, 53.5), (11.5, 55.5), (15.5, 55.5), (19.5, 59.5),
        (22.5, 60.5), (24.0, 61.5), (24.0, 66.5), (22.0, 68.0), (20.0, 69.8),
        (19.0, 71.8), (15.0, 73.2), (11.5, 74.8), (8.0, 76.0), (7.5, 74.2), (6.0, 72.0),
    ],
    "BoB": [
        (6.0, 82.5), (9.5, 82.5), (10.5, 80.8), (13.5, 81.0), (15.5, 82.0),
        (16.8, 83.8), (19.0, 86.0), (20.5, 88.0), (20.5, 91.5), (18.0, 93.2),
        (14.5, 92.5), (14.0, 91.8), (6.0, 91.8),
    ],
}


def _in_polygon(lat, lon, poly):
    inside = False
    n = len(poly)
    j = n - 1
    for i in range(n):
        yi, xi = poly[i]
        yj, xj = poly[j]
        if ((yi > lat) != (yj > lat)) and (lon < (xj - xi) * (lat - yi) / ((yj - yi) or 1e-12) + xi):
            inside = not inside
        j = i
    return inside


def _in_bounds(lat, lon, poly, box):
    return box[0] <= lat <= box[1] and box[2] <= lon <= box[3] and _in_polygon(lat, lon, poly)


def _sample_ocean_point(rng, poly, box):
    la0, la1, lo0, lo1 = box
    for _ in range(500):
        lat = float(rng.uniform(la0, la1))
        lon = float(rng.uniform(lo0, lo1))
        if _in_bounds(lat, lon, poly, box):
            return lat, lon
    raise RuntimeError(f"Failed to sample an ocean point inside box {box}")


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
        poly = OCEAN_POLYGONS[key]
        for i in range(12):
            in_cluster = key == "AS" and i < 5
            step = 0.08 if in_cluster else 0.25
            box = (CLUSTER[0] + 0.5, CLUSTER[1] - 0.5, CLUSTER[2] + 0.5, CLUSTER[3] - 0.5) if in_cluster else bbox
            walk_box = CLUSTER if in_cluster else bbox
            lat, lon = _sample_ocean_point(rng, poly, box)
            t = start + timedelta(days=float(rng.uniform(0, 10)))
            cycle = 1
            while t <= end:
                for _ in range(25):
                    cand_lat = float(np.clip(lat + rng.normal(0, step), walk_box[0], walk_box[1]))
                    cand_lon = float(np.clip(lon + rng.normal(0, step), walk_box[2], walk_box[3]))
                    if _in_bounds(cand_lat, cand_lon, poly, walk_box):
                        lat, lon = cand_lat, cand_lon
                        break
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
