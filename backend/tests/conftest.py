import os, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["AUTO_SEED_SAMPLE"] = "false"
os.environ["SCHEDULER_ENABLED"] = "false"
os.environ["LLM_PROVIDER"] = "none"
import pytest
from app import main
from app.db import init_db, SessionLocal


@pytest.fixture(scope="session")
def db():
    init_db()
    s = SessionLocal()
    main.seed_sample(s)
    yield s
    s.close()


@pytest.fixture(scope="session")
def client(db):
    from fastapi.testclient import TestClient
    with TestClient(main.app) as c:
        yield c
