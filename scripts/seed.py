"""Reset the database and reload the SYNTHETIC sample dataset:  python scripts/seed.py"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.db import Base, engine, SessionLocal
from app import main

Base.metadata.drop_all(engine); Base.metadata.create_all(engine)
with SessionLocal() as db:
    print("Ingestion stats:", main.seed_sample(db))
print("Done. Start the app with:  python run.py")
