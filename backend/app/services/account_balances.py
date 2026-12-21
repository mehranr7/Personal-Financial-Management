from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Account, Institution, Transaction


def statement_balances(db: Session, account: Account, through: date) -> dict[date, Decimal]:
    rows = db.execute(
        select(Transaction.posting_date, Transaction.balance_after)
        .where(
            Transaction.account_id == account.id,
            Transaction.currency == account.currency,
            Transaction.is_finalized.is_(True),
            Transaction.balance_after.is_not(None),
            Transaction.posting_date <= through,
        )
        .order_by(Transaction.posting_date.desc(), Transaction.transaction_date.desc(),
                  Transaction.created_at.desc(), Transaction.id.desc())
    )
    daily = {}
    for day, amount in rows:
        daily.setdefault(day, amount)
    if account.current_balance is not None and account.balance_as_of and account.balance_as_of <= through:
        daily.setdefault(account.balance_as_of, account.current_balance)
    return daily


def ledger_balance(
    db: Session, account: Account, through: date, today: date, statements: dict[date, Decimal]
) -> tuple[Decimal | None, date | None, date | None]:
    if not statements:
        balance = account.current_balance if account.balance_as_of is None and through == today else None
        return balance, None, None
    snapshot = max(statements)
    balance = statements[snapshot]
    latest = snapshot
    for day, amount, fee, metadata in db.execute(
        select(Transaction.posting_date, Transaction.amount, Transaction.fee_amount, Transaction.raw_metadata)
        .where(
            Transaction.account_id == account.id,
            Transaction.currency == account.currency,
            Transaction.is_finalized.is_(True),
            Transaction.posting_date > snapshot,
            Transaction.posting_date <= through,
        )
    ):
        if account.institution == Institution.PAYPAL and (metadata or {}).get("balance_impact", "").casefold() == "memo":
            continue
        balance += amount + (fee or Decimal(0))
        latest = max(latest, day)
    return balance, snapshot, latest


def portfolio_balance(db: Session, accounts: list[Account], through: date, today: date) -> tuple[Decimal | None, int]:
    known = [
        balance for account in accounts
        if (balance := ledger_balance(db, account, through, today, statement_balances(db, account, through))[0])
        is not None
    ]
    return (sum(known, Decimal(0)) if known else None), len(known)
