"""Reconcile confirmed cashback rules against finalized, same-account credits."""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from sqlalchemy import select

from ..models import Transaction, TransactionType

CENT = Decimal("0.01")


def cashback_amount(charge, percent):
    return (charge * Decimal(str(percent)) / 100).quantize(CENT, rounding=ROUND_HALF_UP)


def cashback_rows(payments, matched, by_id, month, end, today, schedule, cash_effect, names):
    credits = defaultdict(list)
    for tx in by_id.values():
        if tx.transaction_type == TransactionType.CASHBACK and cash_effect(tx) > 0:
            credits[tx.account_id, tx.posting_date, cash_effect(tx)].append(tx)

    events = []
    claims = defaultdict(list)
    for index, payment in enumerate(payments, 1):
        rule = (payment.metadata_json or {}).get("cashback")
        if not rule:
            continue
        delay = timedelta(days=rule["delay_days"])
        links = matched[payment.id]
        dates = set(links) | set(schedule(payment, month - delay, end))
        for due in sorted(dates):
            debit = by_id.get(links.get(due))
            paid = debit.posting_date if debit else due
            if (rule.get("end_date") and paid.isoformat() > rule["end_date"]) or (
                rule.get("start_date") and paid.isoformat() < rule["start_date"]
            ):
                continue
            expected = paid + delay
            value = cashback_amount(
                -cash_effect(debit) if debit else payment.expected_amount, rule["percent"]
            )
            if not value:
                continue
            candidates = []
            if debit:
                for offset in (0, -1, 1):
                    day = expected + timedelta(days=offset)
                    if day >= paid:
                        candidates.extend(credits.get((debit.account_id, day, value), []))
            for credit in candidates:
                claims[credit.id].append((payment.id, due))
            label = payment.display_name if names else f"Commitment {index}"
            events.append((label, expected, value, debit, candidates))

    result = []
    received = set()
    for name, expected, value, debit, candidates in events:
        credit = (
            candidates[0] if len(candidates) == 1 and len(claims[candidates[0].id]) == 1 else None
        )
        if credit:
            received.add(credit.id)
            status = "received"
        elif candidates:
            status = "ambiguous"
        elif expected < today:
            status = "missing" if debit else "unconfirmed"
        else:
            status = "expected"
        day = credit.posting_date if credit else expected
        if month <= day < end:
            result.append(
                dict(
                    name=name,
                    date=day.isoformat(),
                    amount=format(value, ".4f"),
                    status=status,
                    transaction_id=credit.id if credit else None,
                    payment_id=debit.id if debit else None,
                )
            )
    return sorted(result, key=lambda r: r["date"]), received


def cashback_suggestions(db, payments, cash_effect):
    """Offer a rule only after repeated unambiguous linked debit/bonus pairs."""
    payments = [p for p in payments if p.active and p.confirmed and p.currency == "EUR"]
    links = {
        p.id: set(((p.metadata_json or {}).get("matched_transactions") or {}).values())
        for p in payments
    }
    if not any(links.values()):
        return {}
    txs = db.scalars(
        select(Transaction).where(
            Transaction.is_finalized.is_(True),
            Transaction.currency == "EUR",
            Transaction.transaction_type.in_(
                [TransactionType.EXPENSE, TransactionType.FEE, TransactionType.CASHBACK]
            ),
        )
    ).all()
    credits = [
        tx for tx in txs if tx.transaction_type == TransactionType.CASHBACK and cash_effect(tx) > 0
    ]
    by_id = {tx.id: tx for tx in txs if cash_effect(tx) < 0}
    claims = defaultdict(set)
    pairs = defaultdict(list)
    for p in payments:
        for tx_id in links[p.id]:
            tx = by_id.get(tx_id)
            if not tx:
                continue
            for credit in credits:
                delay = (credit.posting_date - tx.posting_date).days
                if tx.account_id != credit.account_id or not 0 <= delay <= 14:
                    continue
                percent = (100 * cash_effect(credit) / -cash_effect(tx)).quantize(CENT)
                if not 0 < percent <= 100 or cashback_amount(
                    -cash_effect(tx), percent
                ) != cash_effect(credit):
                    continue
                claims[credit.id].add((p.id, tx.id))
                pairs[p.id, percent, delay, credit.merchant_id, tx.account_id].append((tx, credit))
    suggestions = defaultdict(list)
    for (pid, rate, delay, _, _), rows in pairs.items():
        valid = [tx for tx, credit in rows if len(claims[credit.id]) == 1]
        dates = {tx.posting_date for tx in valid}
        if len(dates) >= 2 and len({-cash_effect(tx) for tx in valid}) == 1:
            suggestions[pid].append(
                dict(
                    percent=str(rate),
                    delay_days=delay,
                    count=len(dates),
                    gross=str(-cash_effect(valid[0])),
                    start_date=min(dates).isoformat(),
                )
            )
    return {
        p.id: suggestions[p.id][0]
        for p in payments
        if len(suggestions[p.id]) == 1 and not (p.metadata_json or {}).get("cashback")
    }
