from __future__ import annotations

import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from ..models import Transaction
from .monthly import cash_effect, shift_month


_STATEMENT_DATE = r"\d{2}\.\d{2}\.(?:\d{4}|\d{2})"
_ITEMIZED_PERIOD = re.compile(
    rf"(?<![\d.,])(?P<amount>\d+[.,]\d{{2}})\s*(?:EUR|€)\s*"
    rf"(?P<start>{_STATEMENT_DATE})\s*[-–]\s*(?P<end>{_STATEMENT_DATE})(?!\d)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class MonthlyDebit:
    transaction: Transaction
    month: date
    amount: Decimal


def _statement_date(value: str) -> date:
    day, month, year = value.split(".")
    return date(int(f"20{year}" if len(year) == 2 else year), int(month), int(day))


def _monthly_debit(transaction: Transaction) -> MonthlyDebit | None:
    description = transaction.original_description
    bank_code = (transaction.raw_metadata or {}).get("bank_transaction_code", "")
    if transaction.currency != "EUR" or not (
        "folgelastschrift" in description.casefold()
        or str(bank_code).startswith("PMNT/RDDT/ESDD")
    ):
        return None

    periods = []
    for match in _ITEMIZED_PERIOD.finditer(description):
        try:
            start = _statement_date(match["start"])
            end = _statement_date(match["end"])
        except ValueError:
            continue
        if start.day == 1 and end == start.replace(day=monthrange(start.year, start.month)[1]):
            periods.append((start, Decimal(match["amount"].replace(",", "."))))
    if len(periods) != 1:
        return None
    month, amount = periods[0]
    if not (0 < amount <= -cash_effect(transaction) and abs((transaction.posting_date - month).days) <= 7):
        return None
    return MonthlyDebit(transaction, month, amount)


def monthly_billing_series(transactions: list[Transaction]) -> list[MonthlyDebit]:
    debits = sorted(
        (debit for tx in transactions if (debit := _monthly_debit(tx)) is not None),
        key=lambda debit: debit.month,
    )
    if not debits or len({debit.month for debit in debits}) != len(debits):
        return []
    latest = debits[-1].month
    recent = [debit.month for debit in debits if debit.month >= shift_month(latest, -5)]
    if len(recent) < 3 or not any(shift_month(left, 1) == right for left, right in zip(recent, recent[1:])):
        return []
    return debits
