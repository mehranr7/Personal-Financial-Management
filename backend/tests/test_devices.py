import hmac
import json
import os
import secrets

import pytest

from app.companion import key
from app.devices import Registry, protect


def test_sessions_survive_restart_and_individual_revocation(tmp_path):
    def store():
        return Registry(tmp_path / "devices.db", lambda data, decrypt=False: data[::-1])

    devices = store()
    phone = devices.add("Phone", "FULL")
    tablet = devices.add("Tablet", "VIEW")

    def packet(identity, rpc):
        info = json.loads(devices.invitation(identity, "192.168.1.10"))
        secret = bytes.fromhex(info["code"])
        nonce = secrets.token_bytes(16)
        tag = hmac.digest(key(secret, b"rpc" if rpc else b"request"), nonce + b"test", "sha256")
        return (nonce + tag).hex().encode()

    req = packet(phone, True)
    assert store().authenticate(req, b"test", True)[1] == "FULL"
    assert store().authenticate(req, b"test", True) is None
    assert store().authenticate(packet(tablet, True), b"test", True) is None
    req = packet(phone, False)
    store().remove(phone)
    assert devices.authenticate(req, b"test", False) is None
    assert store().authenticate(packet(tablet, False), b"test", False)[1] == "VIEW"
    assert len(store().list()) == 1


@pytest.mark.skipif(os.name != "nt", reason="Uses Windows current user")
def test_dpapi():
    secret = secrets.token_bytes(16)
    encrypted = protect(secret)
    assert encrypted != secret and protect(encrypted, True) == secret


def test_desktop_manager(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from app import devices
    from app.main import app

    monkeypatch.setattr(devices, "addresses", lambda: ["127.0.0.1"])
    monkeypatch.setattr(devices, "PORT", 0)
    registry = Registry(tmp_path / "test.db", lambda data, decrypt=False: data)
    sync = devices.SyncManager(registry)
    monkeypatch.setattr(app.state, "sync", sync, raising=False)
    client = TestClient(app, base_url="http://127.0.0.1:8000", client=("127.0.0.1", 5001))
    url = "/api/desktop/devices"
    assert client.post(url, json={"action": "status"}).status_code == 403
    client.headers["origin"] = "http://127.0.0.1:5173"

    def send(action, **kw):
        result = client.post(url, json=dict(action=action, **kw))
        assert result.status_code == 200, result.text
        assert result.headers["cache-control"] == "no-store"
        return result.json()

    try:
        data = send("add", host="127.0.0.1", label="Phone")
        assert data["active"] and data["matrix"]
        assert "matrix" not in send("status")
        sync.stop()
        sync.resume()
        assert send("qr", identity=data["identity"])["matrix"] == data["matrix"]
        assert not send("pause")["active"]
        sync.resume()
        assert not send("status")["active"]
        send("start", host="127.0.0.1")
        assert not send("remove", identity=data["identity"])["devices"]
        assert not send("status")["active"]
    finally:
        sync.stop()
