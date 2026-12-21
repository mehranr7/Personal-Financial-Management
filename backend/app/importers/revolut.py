from __future__ import annotations

import hashlib
import json
from collections import Counter
from decimal import Decimal

from ..models import Institution, TransactionStatus, TransactionType
from .base import NormalizedTransaction, ParsedImport
from .csv_utils import money, parse_datetime, rows_from_csv

REQUIRED = {
    "Type",
    "Product",
    "Started Date",
    "Completed Date",
    "Description",
    "Amount",
    "Fee",
    "Currency",
    "State",
    "Balance",
}


def _status(value: str) -> TransactionStatus:
    return {
        "COMPLETED": TransactionStatus.BOOKED,
        "REVERTED": TransactionStatus.REVERTED,
        "PENDING": TransactionStatus.PENDING,
        "FAILED": TransactionStatus.FAILED,
    }.get(value.upper(), TransactionStatus.UNKNOWN)


def _kind(type_name: str, amount: Decimal, description: str) -> tuple[TransactionType, bool]:
    text = f"{type_name} {description}".casefold()
    if "refund" in text or "reversal" in text:
        return TransactionType.REFUND, False
    if "cashback" in text or "cash back" in text:
        return TransactionType.CASHBACK, False
    if type_name.casefold() in {"deposit", "transfer", "bank transfer", "cash withdrawal"}:
        return TransactionType.TRANSFER, True
    if amount < 0:
        return TransactionType.EXPENSE, False
    if amount > 0:
        return TransactionType.UNKNOWN, True
    return TransactionType.ADJUSTMENT, True


def parse_revolut_csv(content: bytes) -> ParsedImport:
    rows, encoding = rows_from_csv(content, delimiter=",")
    if not rows or not REQUIRED.issubset(rows[0]):
        raise ValueError("Not a supported Revolut CSV export")

    seen: Counter[str] = Counter()
    transactions: list[NormalizedTransaction] = []
    for row_number, row in enumerate(rows, start=2):
        amount = money(row["Amount"])
        fee = money(row["Fee"])
        state = _status(row["State"])
        kind, needs_review = _kind(row["Type"], amount, row["Description"])
        started = parse_datetime(row["Started Date"], ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S"))
        completed = (
            parse_datetime(row["Completed Date"], ("%Y-%m-%d %H:%M:%S",))
            if row["Completed Date"]
            else started
        )
        identity_fields = {
            key: row[key]
            for key in (
                "Type",
                "Product",
                "Started Date",
                "Completed Date",
                "Description",
                "Amount",
                "Fee",
                "Currency",
                "State",
            )
        }
        base_uid = hashlib.sha256(
            json.dumps(identity_fields, sort_keys=True, ensure_ascii=False).encode("utf-8")
        ).hexdigest()
        occurrence = seen[base_uid]
        seen[base_uid] += 1
        source_uid = f"revolut:{base_uid}:{occurrence}"
        balance = money(row["Balance"]) if row["Balance"] else None
        transactions.append(
            NormalizedTransaction(
                institution=Institution.REVOLUT,
                format_key="revolut_csv",
                account_external_id=f"revolut:{row['Product'] or 'current'}:{row['Currency']}",
                account_name=f"Revolut {row['Product'] or 'Current'}",
                source_uid=source_uid,
                posting_date=completed.date(),
                transaction_date=started,
                amount=amount,
                fee_amount=-abs(fee) if fee else Decimal("0"),
                currency=row["Currency"].upper(),
                description=row["Description"] or row["Type"],
                counterparty=row["Description"] or None,
                status=state,
                transaction_type=kind,
                balance_after=balance,
                needs_review=needs_review or state == TransactionStatus.UNKNOWN,
                metadata={
                    "type": row["Type"],
                    "product": row["Product"],
                    "started_date": row["Started Date"],
                    "completed_date": row["Completed Date"],
                    "state": row["State"],
                    "merchant_category_code": row.get("MCC") or row.get("Merchant Category Code") or None,
                    "row_number": row_number,
                    "encoding": encoding,
                },
            )
        )

    finalized = [tx for tx in transactions if tx.is_finalized]
    return ParsedImport(
        format_key="revolut_csv",
        institution=Institution.REVOLUT,
        transactions=transactions,
        reconciliation={
            "record_count": len(transactions),
            "finalized_count": len(finalized),
            "pending_count": sum(tx.status == TransactionStatus.PENDING for tx in transactions),
            "reverted_count": sum(tx.status == TransactionStatus.REVERTED for tx in transactions),
            "finalized_cash_effect": format(
                sum((tx.amount + tx.fee_amount for tx in finalized), Decimal("0")), "f"
            ),
            "encoding": encoding,
        },
    )
