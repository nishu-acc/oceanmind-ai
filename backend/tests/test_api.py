from app import main


def test_health_overview(client):
    assert client.get("/api/health").json()["status"] == "ok"
    o = client.get("/api/overview").json()
    assert o["profiles"] > 1000 and o["synthetic_data"] is True and o["anomalies"] > 0


def test_anomaly_detail_has_comparison_and_evidence(client):
    a = client.get("/api/anomalies?limit=1").json()["items"][0]
    d = client.get(f"/api/anomalies/{a['id']}").json()
    assert d["comparison"] and d["evidence"]["baseline"]["n"] >= 15 and d["profile"]["levels"]


def test_errors(client, monkeypatch):
    monkeypatch.setattr(main.config, "ARGOVIS_API_KEY", "")
    assert client.get("/api/anomalies/999999").status_code == 404
    assert client.post("/api/analytics/anomalies/run", json={"region": "Nowhere"}).status_code == 404
    assert client.post("/api/monitoring-regions", json={"name": "bad", "lat_min": 10, "lat_max": 5, "lon_min": 1, "lon_max": 2}).status_code == 422
    assert client.post("/api/ingest", json={"source": "argovis"}).status_code == 502  # no API key configured -> clean error


def test_monitoring_region_lifecycle(client):
    r = client.post("/api/monitoring-regions", json={"name": "Test Box", "lat_min": 5, "lat_max": 15, "lon_min": 60, "lon_max": 70})
    assert r.status_code == 201
    rid = r.json()["id"]
    assert client.patch(f"/api/monitoring-regions/{rid}", json={"enabled": False}).json()["enabled"] is False
    assert client.post("/api/monitoring-regions", json={"name": "Test Box", "lat_min": 5, "lat_max": 15, "lon_min": 60, "lon_max": 70}).status_code == 409


def test_copilot_endpoint_and_forecast(client):
    assert client.post("/api/copilot/chat", json={"message": "explain the largest anomaly"}).json()["tool_calls"]
    assert client.post("/api/forecast", json={}).json()["available"] is True
