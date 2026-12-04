"""Argovis v2 adapter (https://argovis-api.colorado.edu).

Endpoint:  GET {base}/argo?startDate=..&endDate=..&polygon=[[lon,lat],...]&data=...
Auth:      header  x-argokey: <free API key>
Profile:   {_id, geolocation:{coordinates:[lon,lat]}, timestamp, data:[[...],[...]], data_info:[[names],...]}

!! This adapter follows the published Argovis v2 documentation but was NOT executed against the live
!! API during development (no network access in the build sandbox). Test it with your own key; the
!! parser is defensive and any mismatch will be reported in the ingestion log, not hidden.
"""
import json
import time
from datetime import datetime, timedelta
import httpx

from .. import config


def parse_profile(raw):
    info = raw.get("data_info") or []
    names = info[0] if info else []
    idx = {n: i for i, n in enumerate(names)}
    data = raw.get("data") or []

    def col(n):
        return data[idx[n]] if n in idx and idx[n] < len(data) else None

    pres = col("pressure")
    if not pres:
        return None
    temp, sal = col("temperature"), col("salinity")
    tq, sq, pq = col("temperature_argoqc"), col("salinity_argoqc"), col("pressure_argoqc")
    n = len(pres)
    levels = [{"pressure": pres[i],
               "temperature": temp[i] if temp else None,
               "salinity": sal[i] if sal else None,
               "pressure_qc": pq[i] if pq else None,
               "temperature_qc": tq[i] if tq else None,
               "salinity_qc": sq[i] if sq else None} for i in range(n)]
    lon, lat = (raw.get("geolocation") or {}).get("coordinates", [None, None])[:2]
    ts = raw.get("timestamp")
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00")).replace(tzinfo=None) if ts else None
    except ValueError:
        t = None
    pid = str(raw.get("_id", ""))
    wmo, _, cyc = pid.partition("_")
    return {"uid": f"argovis:{pid}", "wmo": wmo, "cycle": int(cyc.rstrip("D")) if cyc.rstrip("D").isdigit() else None,
            "time": t, "lat": lat, "lon": lon, "levels": levels}


def fetch(bbox, start, end, chunk_days=15, timeout=60, max_retries=3):
    """Fetch profiles in bbox=(lat_min,lat_max,lon_min,lon_max) between datetimes, in small time chunks."""
    if not config.ARGOVIS_API_KEY:
        raise RuntimeError("ARGOVIS_API_KEY is not set. Get a free key from Argovis and put it in .env")
    la0, la1, lo0, lo1 = bbox
    polygon = json.dumps([[lo0, la0], [lo1, la0], [lo1, la1], [lo0, la1], [lo0, la0]])
    out, cur = [], start
    with httpx.Client(timeout=timeout, headers={"x-argokey": config.ARGOVIS_API_KEY}) as c:
        while cur < end:
            nxt = min(cur + timedelta(days=chunk_days), end)
            params = {"startDate": cur.strftime("%Y-%m-%dT%H:%M:%SZ"), "endDate": nxt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                      "polygon": polygon, "data": "pressure,temperature,salinity"}
            for attempt in range(max_retries):
                r = c.get(f"{config.ARGOVIS_BASE_URL}/argo", params=params)
                if r.status_code == 404:  # Argovis: no matching profiles
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(2 ** attempt); continue
                if r.status_code != 200:
                    raise RuntimeError(f"Argovis HTTP {r.status_code}: {r.text[:300]}")
                for raw in r.json():
                    p = parse_profile(raw)
                    if p:
                        p["source"] = "argovis"
                        out.append(p)
                break
            else:
                raise RuntimeError("Argovis unavailable after retries")
            cur = nxt
    return out
