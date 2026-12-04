from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.db import Alert, Anomaly, ArgoFloat, Base, Measurement, Profile
from app.ingestion.store import replace_synthetic_with_argovis


def _session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return engine, sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)()


def test_argovis_replacement_removes_demo_records_and_preserves_real_records():
    engine, db = _session()
    try:
        demo_float = ArgoFloat(wmo_id="SYN-DEMO")
        real_float = ArgoFloat(wmo_id="WMO-REAL")
        db.add_all([demo_float, real_float])
        db.flush()
        demo_profile = Profile(uid="SYNTHETIC_SAMPLE:demo", float_id=demo_float.id, source="SYNTHETIC_SAMPLE")
        real_profile = Profile(uid="argovis:real", float_id=real_float.id, source="argovis")
        db.add_all([demo_profile, real_profile])
        db.flush()
        db.add(Measurement(profile_id=demo_profile.id))
        demo_anomaly = Anomaly(profile_id=demo_profile.id, region="Arabian Sea", parameter="temperature")
        real_anomaly = Anomaly(profile_id=real_profile.id, region="Arabian Sea", parameter="temperature")
        db.add_all([demo_anomaly, real_anomaly])
        db.flush()
        db.add_all([Alert(anomaly_id=demo_anomaly.id), Alert(anomaly_id=real_anomaly.id)])
        db.commit()

        stats = replace_synthetic_with_argovis(db)

        assert stats == {
            "synthetic_profiles_removed": 1,
            "measurements_removed": 1,
            "anomalies_removed": 1,
            "alerts_removed": 1,
            "floats_removed": 1,
        }
        assert db.query(Profile).filter(Profile.source == "argovis").count() == 1
        assert db.query(Profile).filter(Profile.source == "SYNTHETIC_SAMPLE").count() == 0
        assert db.query(Anomaly).count() == 1
        assert db.query(Alert).count() == 1
        assert db.query(ArgoFloat).count() == 1
        assert replace_synthetic_with_argovis(db)["synthetic_profiles_removed"] == 0
    finally:
        db.close()
        engine.dispose()


def test_argovis_replacement_keeps_demo_records_until_real_data_exists():
    engine, db = _session()
    try:
        demo_float = ArgoFloat(wmo_id="SYN-DEMO")
        db.add(demo_float)
        db.flush()
        db.add(Profile(uid="SYNTHETIC_SAMPLE:demo", float_id=demo_float.id, source="SYNTHETIC_SAMPLE"))
        db.commit()

        stats = replace_synthetic_with_argovis(db)

        assert stats["synthetic_profiles_removed"] == 0
        assert db.query(Profile).filter(Profile.source == "SYNTHETIC_SAMPLE").count() == 1
    finally:
        db.close()
        engine.dispose()
