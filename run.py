"""One-command launcher:  python run.py   ->  http://localhost:8000"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent / "backend"))
import uvicorn

if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=False)
