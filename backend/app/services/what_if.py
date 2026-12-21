from datetime import date
from decimal import Decimal

from sqlalchemy.orm import Session

from ..models import WhatIfExpense
from .monthly import month_report, shift_month


def scenario_months(
    db: Session, items: list[WhatIfExpense], first_month: date, today: date, months: int
) -> list[dict]:
    result = []
    for offset in range(months):
        month = shift_month(first_month, offset)
        report = month_report(db, month, today)["forecast"]
        baseline = Decimal(report["surplus"]) if report["surplus"] is not None else None
        payments = []
        added = Decimal(0)
        for item in items:
            first = item.first_payment
            elapsed = (month.year - first.year) * 12 + month.month - first.month
            repetition, remainder = divmod(elapsed, item.interval_months)
            count = 1 if item.schedule == "once" else item.payment_count
            if not item.enabled or elapsed < 0 or remainder or (count is not None and repetition >= count):
                continue
            added += item.amount
            payments.append({
                "id": item.id,
                "name": item.name,
                "amount": format(item.amount, ".4f"),
                "payment_number": repetition + 1,
                "payment_count": count,
            })
        remaining = baseline - added if baseline is not None else None
        result.append({
            "month": month.strftime("%Y-%m"),
            "closed_month": report["closed_month"],
            "baseline_remaining": report["surplus"],
            "scenario_cost": format(added, ".4f"),
            "remaining": format(remaining, ".4f") if remaining is not None else None,
            "payments": payments,
        })
    return result
