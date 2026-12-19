import csv
import io
import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

import app


def test_dashboard():
    response = TestClient(app.app).get("/")
    assert response.status_code == 200
    assert "SENTINEL / V3" in response.text
    assert "Enable emergency audio" in response.text


def test_legacy_incident_migration_and_resolution(tmp_path, monkeypatch):
    path = tmp_path / "legacy.db"
    monkeypatch.setattr(app, "DB", path)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE alerts(id INTEGER PRIMARY KEY, timestamp REAL, kind TEXT, confidence REAL, evidence TEXT)"
        )
        db.execute("INSERT INTO alerts VALUES(1, 1, 'possible_fall', 0.9, 'test.jpg')")
    client = TestClient(app.app)

    [incident] = client.get("/alerts").json()
    assert incident["evidence"] == "test.jpg"
    assert incident["status"] == "open"
    assert incident["severity"] == "critical"
    assert client.post("/alerts/1/resolve").status_code == 409
    assert client.post("/alerts/1/acknowledge", headers={"origin": "https://example.org"}).status_code == 403
    assert client.post("/alerts/9/acknowledge").status_code == 404

    acknowledged = client.post("/alerts/1/acknowledge").json()
    assert acknowledged["status"] == "acknowledged"
    assert client.post("/alerts/1/acknowledge").json() == acknowledged
    resolved = client.post("/alerts/1/resolve").json()
    assert resolved["status"] == "resolved"
    assert resolved["acknowledged_at"] == acknowledged["acknowledged_at"]
    assert resolved["resolved_at"] >= resolved["acknowledged_at"]
    assert client.post("/alerts/1/resolve").json() == resolved

    assert client.get("/v3/summary").json()["by_kind"] == {"possible_fall": 1}
    [row] = csv.DictReader(io.StringIO(client.get("/v3/report.csv").text))
    assert row["status"] == "resolved"
    assert row["evidence"] == "test.jpg"
