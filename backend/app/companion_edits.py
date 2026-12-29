"""Optional, narrowly scoped category changes for the paired companion."""

import hashlib
import sqlite3
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .api import _apply_transaction_update
from .db import SessionLocal, engine
from .models import Category, Transaction, TransactionType
from .schemas import TransactionUpdate
from .services.monthly import category_path


def token(*parts):
    return hashlib.sha256(repr(parts).encode()).hexdigest()[:32]


def backup():
    source = Path(engine.url.database).resolve()
    target = source.parent / "backups" / f"before-pair-{datetime.now():%Y%m%d-%H%M%S-%f}.db"
    target.parent.mkdir(exist_ok=True)
    with (
        sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as src,
        sqlite3.connect(target) as dst,
    ):
        src.backup(dst)
        if dst.execute("pragma integrity_check").fetchone() != ("ok",):
            raise RuntimeError("Backup failed verification.")


def review(db, edits):
    categories = {c.id: c for c in db.scalars(select(Category))}
    choices = {}
    for c in categories.values():
        path = category_path(c, categories)
        if len(path) >= 2 and path[0].name == "Expenses" and not c.is_income:
            label = " / ".join(node.name for node in path[1:])
            choices[token(c.id, label)] = (c, label)

    rows = db.scalars(
        select(Transaction)
        .where(
            Transaction.is_finalized.is_(True),
            Transaction.currency == "EUR",
            Transaction.amount < 0,
            Transaction.transaction_type == TransactionType.EXPENSE,
            ~Transaction.splits.any(),
        )
        .options(selectinload(Transaction.merchant))
        .order_by(
            Transaction.category_id.is_not(None), Transaction.posting_date.desc(), Transaction.id
        )
        .limit(40)
    ).all()
    by_token = {token(t.id): t for t in rows}

    def revision(t):
        return token(t.updated_at, t.category_id, t.amount, t.classification_source)

    def editable(t):
        return (
            t.classification_source not in {"manual", "refund_match", "confirmed_payment"}
            and not (t.classification_evidence or {}).get("manual")
            and "fully_refunded" not in (t.tags or [])
        )

    conflicts = []
    for edit in edits:
        t = by_token.get(edit["id"])
        target = choices.get(edit["choice"])
        if t and target and t.category_id == target[0].id and t.classification_source == "manual":
            continue  # An acknowledgement may have been lost.
        if not t or not target or not editable(t) or revision(t) != edit["base"]:
            conflicts.append(edit["id"])
            continue
        _apply_transaction_update(db, t, TransactionUpdate(category_id=target[0].id))
        db.flush()

    return {
        "choices": {k: label for k, (_, label) in sorted(choices.items(), key=lambda x: x[1][1])},
        "conflicts": conflicts,
        "rows": [
            {
                "id": k,
                "base": revision(t),
                "date": t.posting_date.isoformat(),
                "name": t.merchant.display_name[:80] if t.merchant else "Purchase",
                "amount": str(t.amount),
                "current": categories[t.category_id].name if t.category_id else None,
                "editable": editable(t),
            }
            for k, t in by_token.items()
        ],
    }


def exchange(edits):
    with SessionLocal.begin() as db:
        if edits:
            db.connection().exec_driver_sql("BEGIN IMMEDIATE")
        return review(db, edits)
