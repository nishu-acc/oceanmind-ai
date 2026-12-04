from app import analytics, forecast, copilot, config
from app.db import Profile, Anomaly, Alert
from app.ingestion import sample
from app.ingestion.store import store_profiles

AS = config.REGIONS["Arabian Sea"]


def test_duplicates_not_reingested(db):
    n = db.query(Profile).count()
    stats = store_profiles(db, sample.generate()[:50], sample.SOURCE)
    assert stats.get("profiles_inserted", 0) == 0 and stats["duplicates_skipped"] == 50
    assert db.query(Profile).count() == n


def test_bad_data_flagged_not_dropped(db):
    assert db.query(Profile).filter(Profile.qc_status == "invalid").count() == 1  # injected invalid coordinates


def test_injected_anomaly_detected_without_false_positives(db):
    """Pipeline test on SYNTHETIC injected data - proves the algorithm, not an ocean event."""
    an = db.query(Anomaly).all()
    assert len(an) >= 5
    c = sample.CLUSTER
    assert all(c[0] <= a.lat <= c[1] and c[2] <= a.lon <= c[3] for a in an)  # nothing flagged outside injected cluster
    assert any(a.severity == "high" for a in an)
    assert all(a.deviation > 0 for a in an)


def test_rerun_creates_no_duplicates(db):
    before = db.query(Anomaly).count()
    assert analytics.detect(db, "Arabian Sea", AS)["new_anomalies"] == 0
    assert db.query(Anomaly).count() == before


def test_one_alert_per_anomaly(db):
    analytics.run_monitoring(db)
    assert db.query(Alert).count() == db.query(Anomaly).count()


def test_insufficient_baseline_is_reported(db):
    r = analytics.detect(db, "tiny", (0, 1, 0, 1))
    assert r["status"] == "no_data"


def test_forecast_chronological_and_honest(db):
    r = forecast.run(db, "Arabian Sea", AS, "temperature", 1, 6)
    assert r["available"] and len(r["forecast"]) == 6 and {m["name"] for m in r["models"]} == {
        "persistence", "seasonal_climatology", "linear_trend_seasonal"}
    assert r["train_period"][1] < r["test_period"][0]
    assert forecast.run(db, "x", (0, 1, 0, 1), "temperature", 1, 6)["available"] is False


def test_copilot_is_grounded(db):
    r = copilot.answer(db, "What anomalies were detected in the last 30 days in the Arabian Sea?")
    ids = r["sources"]["anomaly_ids"]
    assert ids and all(db.get(Anomaly, i) for i in ids)
    assert r["tool_calls"][0]["tool"] == "get_anomalies"
    ev = copilot.answer(db, f"Show the evidence for anomaly {ids[0]}")
    assert ev["tool_calls"][0]["tool"] == "get_anomaly_evidence" and "limitations" in ev["answer"].lower()
    assert "Bay of Bengal" in copilot.answer(db, "Compare temperature between Arabian Sea and Bay of Bengal")["answer"]
