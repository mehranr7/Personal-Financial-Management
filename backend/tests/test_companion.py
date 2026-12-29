import base64
import hmac
import json
from unittest.mock import Mock

import pytest
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.companion import key, respond


def test_reject_unknown_device_before_fetch():
    load = Mock()
    assert respond(b"00" * 48, bytes(16), load) is None
    assert respond(b"", bytes(16), load) is None
    load.assert_not_called()


def test_full_session_routes_match_desktop_and_reject_unlisted_operations():
    import re

    from app.api import router
    from app.companion_full import ALLOWED, forward

    covered = set()
    for route in router.routes:
        path = route.path.removeprefix("/api")
        if path.startswith("/reviews"):
            continue
        pattern = re.sub(r"\{[^}]+\}", ":id", path).lstrip("/")
        for verb in route.methods:
            assert ALLOWED[verb].fullmatch("/" + pattern.replace(":id", "example-id")), route.path
            covered.add((verb, pattern))
    from app.companion_full import ROUTES

    assert covered == {(verb, path) for verb, entries in ROUTES.items() for path in entries.split()}
    for path in (
        "//other",
        "/../admin",
        "/transactions/%2e%2e",
        "/transactions/abc\n",
        "/openapi.json",
    ):
        with pytest.raises(ValueError):
            forward({"path": path, "method": "GET"})
    with pytest.raises(ValueError):
        forward({"path": "/transactions", "method": "DELETE"})


def test_projection_removes_metadata_and_binds_the_challenge():
    secret = bytes(range(16))
    challenge = bytes(range(16, 32))
    tag = hmac.digest(key(secret, b"request"), challenge, "sha256")
    request = (challenge + tag).hex().encode()
    row = dict(
        month="2030-01",
        amount="20",
        income=None,
        expenses="100",
        fixed="60",
        variable="40",
        surplus=None,
        due=[{"name": "Private"}],
    )

    def source():
        return {"currency": "EUR", "months": [row]}

    ciphertext = base64.b64decode(respond(request, secret, source))
    aes = AESGCM(key(secret, b"forecast"))
    with pytest.raises(InvalidTag):
        aes.decrypt(ciphertext[:12], ciphertext[12:], bytes(16))
    clear = aes.decrypt(ciphertext[:12], ciphertext[12:], challenge)
    assert b"Private" not in clear
    assert json.loads(clear)["months"][0]["income"] is None
    seen = set()
    assert base64.b64decode(respond(request, secret, source, seen=seen)) != ciphertext
    assert respond(request, secret, source, seen=seen) is None


def test_offline_review_is_idempotent_and_protects_manual_and_split_rows():
    from datetime import date
    from decimal import Decimal

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    from app.companion_edits import review
    from app.db import Base
    from app.models import (
        Category,
        Transaction,
        TransactionSplit,
        TransactionStatus,
        TransactionType,
    )

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as db:
        root = Category(name="Expenses")
        target = Category(name="Lunch", parent=root)
        other = Category(name="Clothes", parent=root)
        db.add_all([target, other])
        rows = [
            Transaction(
                account_id="example",
                import_batch_id="batch",
                source_hash=str(i),
                source_uid=str(i),
                original_description="Private",
                posting_date=date(2030, 1, i),
                amount=Decimal("-5"),
                currency="EUR",
                status=TransactionStatus.BOOKED,
                transaction_type=TransactionType.EXPENSE,
            )
            for i in range(1, 4)
        ]
        db.add_all(rows)
        db.flush()
        rows[0].splits.append(TransactionSplit(amount=Decimal("-5"), category=other))
        db.commit()
        initial = review(db, [])
        assert len(initial["rows"]) == 2 and "Private" not in str(initial)
        choice = next(k for k, label in initial["choices"].items() if label == "Lunch")
        edits = [dict(id=r["id"], base=r["base"], choice=choice) for r in initial["rows"]]
        rows[1].category, rows[1].classification_source = other, "manual"
        db.flush()
        for _ in range(2):
            assert review(db, edits)["conflicts"] == [edits[1]["id"]]
            assert rows[2].category == target and rows[2].classification_source == "manual"
            assert rows[1].category == other and rows[0].splits[0].category == other
