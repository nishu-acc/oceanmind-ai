"""Central configuration (all secrets come from environment variables)."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

(ROOT / "data").mkdir(exist_ok=True)
DATABASE_URL = os.getenv("DATABASE_URL", f"sqlite:///{ROOT / 'data' / 'oceanmind.db'}")
if DATABASE_URL.startswith("sqlite:///./"):  # make relative sqlite paths project-relative
    DATABASE_URL = f"sqlite:///{ROOT / DATABASE_URL[len('sqlite:///./'):]}"

AUTO_SEED_SAMPLE = os.getenv("AUTO_SEED_SAMPLE", "true").lower() == "true"
ARGOVIS_API_KEY = os.getenv("ARGOVIS_API_KEY", "")
ARGOVIS_BASE_URL = os.getenv("ARGOVIS_BASE_URL", "https://argovis-api.colorado.edu")
SCHEDULER_ENABLED = os.getenv("SCHEDULER_ENABLED", "true").lower() == "true"
MONITOR_INTERVAL_MIN = int(os.getenv("MONITOR_INTERVAL_MIN", "60"))
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "none").split("#")[0].strip().lower()
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_MODEL = os.getenv("LLM_MODEL", "claude-sonnet-5-5")
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1")
FRONTEND_DIR = ROOT / "frontend"

# Named study regions: (lat_min, lat_max, lon_min, lon_max)
REGIONS = {
    "Arabian Sea": (5.0, 25.0, 50.0, 78.0),
    "Bay of Bengal": (5.0, 22.0, 80.0, 100.0),
}
# Depth bins (metres) used for baselines and anomaly detection
DEPTH_BINS = [(0, 50), (50, 150), (150, 300), (300, 600), (600, 2000)]
# Minimum robust scale per parameter (stops tiny MAD values producing absurd z-scores)
MIN_SCALE = {"temperature": 0.3, "salinity": 0.05}
UNITS = {"temperature": "°C", "salinity": "PSU"}
