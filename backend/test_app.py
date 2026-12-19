from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient

import app
import pro


@pytest.fixture(autouse=True)
def incident_database(tmp_path, monkeypatch):
    monkeypatch.setattr(app, "DB", tmp_path / "test.db")


def test_tracking():
    tracker = app.Tracker()
    first = {"label": "person", "confidence": 0.9, "box": [0, 0, 40, 40]}
    second = dict(first, box=[2, 2, 42, 42])
    assert tracker.update([first])[0]["track_id"] == tracker.update([second])[0]["track_id"]
    rows = app.incidents()
    assert len(rows) == 1
    assert rows[0]["label"] == "person"


def test_invalid_frame():
    with pytest.raises(ValueError, match="Invalid JPEG"):
        app.detect(b"bad", app.Tracker(), pro.Rules(), None)


def test_health():
    assert app.health()["status"] == "ok"


def test_websocket_frame_to_evidence(tmp_path, monkeypatch):
    result = SimpleNamespace(
        names={0: "person"},
        boxes=[
            SimpleNamespace(
                cls=np.array(0),
                conf=np.array(0.9),
                xyxy=np.array([[30, 20, 50, 70]]),
            )
        ],
    )
    monkeypatch.setattr(app, "model", SimpleNamespace(predict=lambda *args, **kwargs: [result]))
    monkeypatch.setattr(app, "pose_model", None)
    monkeypatch.setattr(app, "safety_model", None)
    monkeypatch.setattr(app, "ROOT", tmp_path)
    monkeypatch.setattr(pro, "ROOT", tmp_path)
    notifications = []
    monkeypatch.setattr(app, "notify", notifications.append)
    encoded, frame = app.cv2.imencode(".jpg", np.zeros((100, 100, 3), dtype=np.uint8))
    assert encoded

    client = TestClient(app.app)
    with client.websocket_connect("/pro/ws", headers={"origin": "http://testserver"}) as socket:
        socket.send_json({"zone": [0.2, 0.2, 0.8, 0.8]})
        for frame_number in range(3):
            socket.send_bytes(frame.tobytes())
            data = socket.receive_json()
            assert data["counts"] == {"person": 1}
            assert sum(map(sum, data["heatmap"])) == frame_number + 1

    [event] = data["alerts"]
    assert event["kind"] == "zone_entry"
    assert event["status"] == "open"
    assert event["severity"] == pro.severity("zone_entry")
    assert notifications == [event]
    assert client.get(f"/evidence/{event['evidence']}").status_code == 200
    assert client.get("/alerts").json()[0]["id"] == event["id"]
