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
