from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

from ..models import Institution, TransactionStatus, TransactionType
from .base import NormalizedTransaction, ParsedImport
from .csv_utils import money, parse_datetime, rows_from_csv

REQUIRED = {
    "Date",
    "Time",
    "TimeZone",
    "Name",
    "Type",
    "Status",
    "Currency",
    "Gross",
    "Fee",
    "Net",
    "Transaction ID",
    "Reference Txn ID",
    "Balance",
    "Balance Impact",
}


def _status(value: str) -> TransactionStatus:
    return {
        "completed": TransactionStatus.BOOKED,
        "cleared": TransactionStatus.BOOKED,
        "processing": TransactionStatus.PROCESSING,
        "pending": TransactionStatus.PENDING,
        "reversed": TransactionStatus.REVERTED,
        "denied": TransactionStatus.FAILED,
        "failed": TransactionStatus.FAILED,
    }.get(value.casefold(), TransactionStatus.UNKNOWN)


def _kind(type_name: str, amount: Decimal, balance_impact: str) -> tuple[TransactionType, bool]:
    text = type_name.casefold()
    if "bonus" in text or "cashback" in text or "cash back" in text:
        return TransactionType.CASHBACK, False
    if "refund" in text:
        return TransactionType.REFUND, False
    if "reversal" in text:
        return TransactionType.REFUND, True
    if any(word in text for word in ("withdrawal", "bank deposit", "transfer")):
        return TransactionType.TRANSFER, True
    if any(word in text for word in ("payment", "bill", "purchase", "subscription")):
        return (TransactionType.EXPENSE if amount < 0 else TransactionType.UNKNOWN), amount >= 0
    if balance_impact.casefold() == "memo":
        return TransactionType.TRANSFER, True
    return (TransactionType.EXPENSE if amount < 0 else TransactionType.UNKNOWN), True


def _paypal_datetime(row: dict[str, str]) -> datetime:
    value = parse_datetime(
        f"{row['Date']} {row['Time']}",
        ("%d/%m/%Y %H:%M:%S", "%m/%d/%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S"),
    )
    zone = row.get("TimeZone", "").upper()
    if zone in {"CET", "CEST"}:
        return value.replace(tzinfo=ZoneInfo("Europe/Berlin"))
    if zone in {"UTC", "GMT"}:
        return value.replace(tzinfo=ZoneInfo("UTC"))
    return value


def parse_paypal_csv(content: bytes) -> ParsedImport:
    rows, encoding = rows_from_csv(content, delimiter=",")
    if not rows or not REQUIRED.issubset(rows[0]):
        raise ValueError("Not a supported PayPal CSV export")

    transactions: list[NormalizedTransaction] = []
    warnings: list[dict[str, object]] = []
    for row_number, row in enumerate(rows, start=2):
        gross = money(row["Gross"])
        fee = money(row["Fee"])
        net = money(row["Net"])
        if net != gross + fee:
            warnings.append(
                {
                    "code": "paypal_net_mismatch",
                    "row": row_number,
                    "message": "Gross plus fee does not equal Net",
                }
            )
        status = _status(row["Status"])
        kind, needs_review = _kind(row["Type"], gross, row["Balance Impact"])
        tx_datetime = _paypal_datetime(row)
        transaction_id = row["Transaction ID"]
        if not transaction_id:
            raise ValueError(f"PayPal row {row_number} has no Transaction ID")
        description = row.get("Item Title") or row.get("Subject") or row["Name"] or row["Type"]
        balance = money(row["Balance"]) if row["Balance"] else None
        transactions.append(
            NormalizedTransaction(
                institution=Institution.PAYPAL,
                format_key="paypal_csv",
                account_external_id=f"paypal:{row['Currency'].upper()}",
                account_name="PayPal",
                source_uid=f"paypal:{transaction_id}",
                posting_date=tx_datetime.date(),
                transaction_date=tx_datetime,
                amount=gross,
                fee_amount=fee,
                currency=row["Currency"].upper(),
                description=description,
                counterparty=row["Name"] or None,
                status=status,
                transaction_type=kind,
                balance_after=balance,
                needs_review=needs_review or status == TransactionStatus.UNKNOWN,
                metadata={
                    "transaction_id": transaction_id,
                    "reference_transaction_id": row["Reference Txn ID"] or None,
                    "type": row["Type"],
                    "status": row["Status"],
                    "gross": format(gross, "f"),
                    "fee": format(fee, "f"),
                    "net": format(net, "f"),
                    "balance_impact": row["Balance Impact"],
                    "item_title": row.get("Item Title") or None,
                    "merchant_category_code": row.get("MCC") or row.get("Merchant Category Code") or None,
                    "row_number": row_number,
                    "encoding": encoding,
                },
            )
        )

    finalized = [tx for tx in transactions if tx.is_finalized]
    return ParsedImport(
        format_key="paypal_csv",
        institution=Institution.PAYPAL,
        transactions=transactions,
        warnings=warnings,
        reconciliation={
            "record_count": len(transactions),
            "finalized_count": len(finalized),
            "non_finalized_count": len(transactions) - len(finalized),
            "finalized_cash_effect": format(
                sum((tx.amount + tx.fee_amount for tx in finalized), Decimal("0")), "f"
            ),
            "encoding": encoding,
        },
    )
