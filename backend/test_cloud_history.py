
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
import pytest

from app import initialize_schema
from cloud_history import CloudHistory, ConcurrentWrite
from operator_access import install_operator_access


def test_cloud_history_survives_new_instances_and_retries_a_conflict(monkeypatch):
    objects = {}
    versions = iter(["revision-one", "revision-two", "revision-three"])
    writes = [0]
    race = [True]

    def store(self, operation, path, **data):
        key = (self.prefix, path)
        if operation == "read":
            return objects.get(key, {"missing": True})
        if key in objects and race[0]:
            race[0] = False
            objects[key]["etag"] = next(versions)
            raise ConcurrentWrite("Test concurrent update")
        if key in objects:
            assert objects[key]["etag"] == data["etag"]
        objects[key] = {"data": data["data"], "etag": next(versions)}
        writes[0] += 1
        return {"etag": objects[key]["etag"]}

    monkeypatch.setattr(CloudHistory, "blob", store)
    first = CloudHistory("preview", initialize_schema)
    second = CloudHistory("preview", initialize_schema)
    first.ensure_ready()
    second.ensure_ready()
    first.query(
        lambda db: db.execute(
            "INSERT INTO alerts (timestamp, kind) VALUES (1, 'possible_fall')"
        ).lastrowid,
        write=True,
    )
    rows = second.query(lambda db: db.execute("SELECT id, kind FROM alerts").fetchall())
    assert len(rows) == 1
    assert rows[0]["kind"] == "possible_fall"
    assert writes[0] == 2
    assert CloudHistory("production", initialize_schema).query(
        lambda db: db.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    ) == 0


def test_operator_sign_in_protects_http_and_websocket(monkeypatch):
    mock_code = "test-operator-code-" + "X" * 20
    monkeypatch.setenv("SENTINEL_ACCESS_CODE", mock_code)
    monkeypatch.setenv("SENTINEL_SESSION_KEY", "test-session-key-" + "Y" * 32)
    probe = FastAPI()

    @probe.get("/alerts")
    def alerts():
        return []

    @probe.websocket("/pro/ws")
    async def stream(socket: WebSocket):
        await socket.accept()
        await socket.send_text("connected")

    install_operator_access(probe, lambda request: True)
    client = TestClient(probe, base_url="https://sentinel.test")
    assert client.get("/alerts").status_code == 401
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("wss://sentinel.test/pro/ws"):
            pass
    assert client.post("/login", json={"code": "invalid"}).status_code == 401
    assert client.post("/login", json={"code": mock_code}).status_code == 200
    assert client.get("/alerts").status_code == 200
    with client.websocket_connect("wss://sentinel.test/pro/ws") as socket:
        assert socket.receive_text() == "connected"
    assert client.post("/logout", follow_redirects=False).status_code == 303
    assert client.get("/alerts").status_code == 401
