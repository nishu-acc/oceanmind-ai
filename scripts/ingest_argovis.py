"""Ingest REAL ARGO profiles from Argovis:  python scripts/ingest_argovis.py "Arabian Sea" 90
Requires ARGOVIS_API_KEY in .env. (Optionally run `python scripts/seed.py` first ONLY if you want synthetic data;
for a real-data-only DB, delete data/oceanmind.db and set AUTO_SEED_SAMPLE=false.)"""
import sys
from datetime import timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app import config, analytics
from app.db import init_db, SessionLocal, MonitoringRegion, utcnow
from app.ingestion import argovis
from app.ingestion.store import store_profiles, replace_synthetic_with_argovis

region = sys.argv[1] if len(sys.argv) > 1 else "Arabian Sea"
days = int(sys.argv[2]) if len(sys.argv) > 2 else 90
init_db()
with SessionLocal() as db:
    profs = argovis.fetch(config.REGIONS[region], utcnow() - timedelta(days=days), utcnow())
    print(f"Fetched {len(profs)} profiles")
    print(store_profiles(db, profs, "argovis"))
    print({"replacement": replace_synthetic_with_argovis(db)})
    b = config.REGIONS[region]
    if not db.query(MonitoringRegion).filter_by(name=region).first():
        db.add(MonitoringRegion(name=region, lat_min=b[0], lat_max=b[1], lon_min=b[2], lon_max=b[3])); db.commit()
    print(analytics.run_monitoring(db))
