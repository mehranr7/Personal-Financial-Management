from __future__ import annotations

import re
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..models import (
    Category,
    ReviewStatus,
    Transaction,
    TransactionType,
    TransferLink,
    utcnow,
)
from ..taxonomy import ensure_category_path


def _category(db: Session, name: str) -> Category | None:
    return db.scalar(select(Category).where(func.lower(Category.name) == name.casefold()))


def _resolve_reviews(transaction: Transaction, resolution: str) -> None:
    for review in transaction.reviews:
        if review.status == ReviewStatus.OPEN:
            review.status = ReviewStatus.RESOLVED
            review.resolution = resolution
            review.resolved_at = utcnow()


def _strong_outgoing_transfer(transaction: Transaction) -> bool:
    description = transaction.original_description.casefold()
    bank_code = str((transaction.raw_metadata or {}).get("bank_transaction_code") or "")
    return bool(
        re.search(r"\boba[a-z0-9]{8,}\b", description)
        or "open banking" in description
        or "PMNT/IRCT" in bank_code.upper()
        or (
            transaction.transaction_type == TransactionType.TRANSFER
            and any(word in description for word in ("transfer", "überweisung", "deposit"))
        )
    )


def reconcile_internal_transfers(db: Session) -> int:
    uncategorized = _category(db, "Uncategorized")
    local_mode = get_settings().classification_mode == "local_ml"
    transactions = db.scalars(
        select(Transaction)
        .options(
            selectinload(Transaction.account),
            selectinload(Transaction.reviews),
        )
        .where(Transaction.is_finalized.is_(True))
        .order_by(Transaction.posting_date, Transaction.created_at)
    ).all()
    incoming = [
        item
        for item in transactions
        if item.amount > 0
        and item.account.is_owned
        and (
            item.transaction_type == TransactionType.TRANSFER
            or "open banking deposit" in item.original_description.casefold()
        )
    ]
    outgoing = [
        item
        for item in transactions
        if item.amount < 0 and item.account.is_owned and _strong_outgoing_transfer(item)
    ]
    used_incoming: set[str] = set()
    matched = 0
    transfer_category = uncategorized
    for debit in outgoing:
        candidates = [
            credit
            for credit in incoming
            if credit.id not in used_incoming
            and credit.account_id != debit.account_id
            and credit.currency == debit.currency
            and credit.amount == abs(debit.amount)
            and abs((credit.posting_date - debit.posting_date).days) <= 2
        ]
        if not candidates:
            continue
        credit = min(
            candidates,
            key=lambda item: (
                abs((item.posting_date - debit.posting_date).days),
                abs(item.created_at - debit.created_at),
            ),
        )
        used_incoming.add(credit.id)
        if local_mode and matched == 0:
            transfer_category = ensure_category_path(db, ["Transfers", "Between my accounts"])
        for transaction, counterpart in ((debit, credit), (credit, debit)):
            transaction.transaction_type = TransactionType.TRANSFER
            transaction.category = transfer_category
            transaction.needs_review = False
            transaction.classification_confidence = Decimal("0.99")
            transaction.classification_source = "internal_transfer_match"
            transaction.classification_explanation = (
                "Matched an equal and opposite movement between two owned accounts."
            )
            transaction.classification_evidence = {
                "counterpart_transaction_id": counterpart.id,
                "amount": format(abs(transaction.amount), "f"),
                "date_distance_days": abs(
                    (transaction.posting_date - counterpart.posting_date).days
                ),
            }
            _resolve_reviews(transaction, "Resolved as an internal transfer")
        existing = db.scalar(
            select(TransferLink).where(
                TransferLink.outgoing_id == debit.id,
                TransferLink.incoming_id == credit.id,
            )
        )
        if existing is None:
            db.add(
                TransferLink(
                    outgoing=debit,
                    incoming=credit,
                    status="confirmed",
                    confidence=Decimal("0.99"),
                    evidence={"equal_amount": True, "owned_accounts": True},
                    confirmed_at=utcnow(),
                )
            )
        else:
            existing.status = "confirmed"
            existing.confidence = Decimal("0.99")
            existing.confirmed_at = utcnow()
        matched += 1
    return matched


def reconcile_refunds(db: Session) -> int:
    transactions = db.scalars(
        select(Transaction)
        .options(
            selectinload(Transaction.merchant),
            selectinload(Transaction.category),
            selectinload(Transaction.reviews),
        )
        .where(Transaction.is_finalized.is_(True))
        .order_by(Transaction.posting_date)
    ).all()
    expenses = [
        item
        for item in transactions
        if item.amount < 0
        and item.transaction_type in {TransactionType.EXPENSE, TransactionType.FEE}
    ]
    refunds = [
        item
        for item in transactions
        if item.amount > 0 and item.transaction_type == TransactionType.REFUND
    ]
    used_expenses: set[str] = set()
    refunded: dict[str, Decimal] = {}
    matched = 0
    for refund in refunds:
        reference = (refund.raw_metadata or {}).get("reference_transaction_id")
        referenced = [
            expense
            for expense in expenses
            if reference
            and expense.account_id == refund.account_id
            and expense.currency == refund.currency
            and expense.posting_date <= refund.posting_date
            and (expense.raw_metadata or {}).get("transaction_id") == reference
        ]
        candidates = [
            expense
            for expense in expenses
            if expense.id not in used_expenses
            and refund.merchant_id
            and expense.merchant_id == refund.merchant_id
            and expense.currency == refund.currency
            and abs(expense.amount) == refund.amount
            and expense.posting_date <= refund.posting_date
            and refund.posting_date - expense.posting_date <= timedelta(days=180)
        ]
        matches = referenced if reference else candidates
        if len(matches) != 1:
            continue
        expense = matches[0]
        cumulative = refunded.get(expense.id, Decimal("0")) + refund.amount
        if cumulative > abs(expense.amount):
            continue
        refunded[expense.id] = cumulative
        full = cumulative == abs(expense.amount)
        used_expenses.add(expense.id)
        refund.category = expense.category
        refund.tags = sorted(set(refund.tags or []) | {"refund"})
        if full:
            expense.tags = sorted(set(expense.tags or []) | {"fully_refunded"})
        refund.needs_review = False
        expense.needs_review = False
        refund.classification_confidence = Decimal("1.00")
        refund.classification_source = "refund_match"
        refund.classification_explanation = (
            "Matched by bank reference." if reference else "Matched by merchant and amount."
        )
        refund.classification_evidence = {
            "original_transaction_id": expense.id,
            "fully_refunded": full,
        }
        if full and expense.classification_source != "manual":
            expense.classification_confidence = Decimal("1.00")
            expense.classification_source = "fully_refunded"
            expense.classification_explanation = (
                "This purchase was fully refunded and has zero net spending impact."
            )
            expense.classification_evidence = {
                "refund_transaction_id": refund.id,
                "fully_refunded": True,
            }
        if full:
            _resolve_reviews(expense, "Resolved because the purchase was fully refunded")
        _resolve_reviews(refund, "Matched to the original purchase")
        matched += 1
    return matched


def reconcile_financial_relationships(db: Session) -> dict[str, Any]:
    return {
        "internal_transfers": reconcile_internal_transfers(db),
        "refund_pairs": reconcile_refunds(db),
    }
