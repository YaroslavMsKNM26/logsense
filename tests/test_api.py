"""Інтеграційні тести REST API."""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.api.main import app

client = TestClient(app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_demo_and_endpoints():
    r = client.post("/api/runs/demo", json={"sessions": 300, "anomaly_rate": 0.1})
    assert r.status_code == 200
    rid = r.json()["run"]["id"]
    assert client.get(f"/api/runs/{rid}/templates").json()
    an = client.get(f"/api/runs/{rid}/anomalies", params={"method": "markov"}).json()
    assert an and "reason" in an[0]
    grp = client.get(f"/api/runs/{rid}/groups/{an[0]['group_id']}").json()
    assert grp
    ev = client.get(f"/api/runs/{rid}/evaluation").json()
    assert {"rules", "pca", "iforest", "markov"} <= set(ev)
    assert client.get(f"/api/runs/{rid}/search", params={"q": "error"}).status_code == 200
    assert client.get(f"/api/runs/{rid}/records", params={"level": "ERROR"}).json()["total"] >= 0
    assert client.delete(f"/api/runs/{rid}").status_code == 200
    assert client.get(f"/api/runs/{rid}").status_code == 404


def test_upload():
    text = "\n".join(f"2026-11-20 09:00:{i:02d} INFO [svc] Request {i} processed in {i * 3} ms" for i in range(50))
    r = client.post("/api/runs/upload", files={"file": ("a.log", text.encode())}, data={"parser": "regex"})
    assert r.status_code == 200
    assert r.json()["run"]["n_templates"] == 1


def test_validation_errors():
    assert client.post("/api/runs/demo", json={"sessions": 10}).status_code == 422
    assert client.get("/api/runs/99999").status_code == 404
    r = client.post("/api/runs/upload", files={"file": ("e.log", b"   ")})
    assert r.status_code == 400
