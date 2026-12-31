from __future__ import annotations

import re
from calendar import monthrange
from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session, object_session, selectinload

from ..models import Account, Category, MonthlyForecastDefaults, MonthlyPlan, RecurringPayment, Transaction, TransactionSplit
from ..models import TransactionType as Kind
from ..taxonomy import DINING, EXPENSE_GROUPS, GROCERIES, HOME, RENT
from .account_balances import portfolio_balance
from .cashback import cashback_rows
from .living_forecast import compare_windows, forecast_living, regular_activity

ZERO = Decimal(0)
LIVING_COST_DEFAULT_PATHS = (
    (GROCERIES, "Supermarkets"),
    (GROCERIES, "Bakery"),
    (DINING,),
    ("Personal care", "Drugstores"),
    (HOME, "Laundry"),
)
AMAZON = re.compile(r"\b(?:amazon|amzn)\b", re.IGNORECASE)


def cash_effect(transaction: Transaction) -> Decimal:
    return transaction.amount + (transaction.fee_amount or ZERO)


def spending_parts(transaction: Transaction) -> list[tuple[Category | None, Decimal]]:
    effect = cash_effect(transaction)
    debit = transaction.transaction_type in {Kind.EXPENSE, Kind.FEE} and effect < 0
    credit = transaction.transaction_type in {Kind.REFUND, Kind.CASHBACK} and effect > 0
    if not debit and not credit:
        return []
    if transaction.splits:
        direction = 1 if debit else -1
        return [(split.category, abs(split.amount) * direction) for split in transaction.splits]
    if credit and transaction.classification_source == "refund_match":
        original_id = (transaction.classification_evidence or {}).get("original_transaction_id")
        db = object_session(transaction)
        original = db.get(Transaction, original_id) if db is not None and original_id else None
        if original and original.splits:
            total = sum((abs(split.amount) for split in original.splits), ZERO)
            if total:
                left = effect
                parts = []
                for split in original.splits[:-1]:
                    share = min(
                        left, (effect * abs(split.amount) / total).quantize(Decimal("0.0001"))
                    )
                    parts.append((split.category, -share))
                    left -= share
                return [*parts, (original.splits[-1].category, -left)]
        if original:
            return [(original.category, -effect)]
    return [(transaction.category, -effect)]


def period_totals(transactions: list[Transaction]) -> tuple[Decimal, Decimal]:
    income = sum(
        (max(ZERO, cash_effect(tx)) for tx in transactions if tx.transaction_type == Kind.INCOME),
        ZERO,
    )
    return income, sum((amount for tx in transactions for _, amount in spending_parts(tx)), ZERO)


def shift_month(value: date, offset: int) -> date:
    year, month = divmod(value.year * 12 + value.month - 1 + offset, 12)
    return date(year, month + 1, 1)


def commitment_end(settings: dict) -> tuple[str, str | None, int | None]:
    mode = settings.get("end_mode")
    end_date = settings.get("end_date")
    remaining = settings.get("remaining_installments")
    if remaining is None and settings.get("total_installments") is not None:
        remaining = max(0, settings["total_installments"] - settings.get("occurrences_paid", 0))
    if mode is None:
        mode = "installments" if remaining is not None else "date" if end_date else "open"
    elif mode == "unknown":
        mode = "open"
    return mode, end_date if mode == "date" else None, remaining if mode == "installments" else None


def is_calendar_monthly(payment: RecurringPayment) -> bool:
    # Older records omitted the schedule. Respect explicit fixed intervals, even 30 days.
    schedule = (payment.metadata_json or {}).get("schedule")
    return schedule == "calendar_monthly" or (schedule is None and payment.cadence_days == 30)


def forecast_dates(payment: RecurringPayment, start: date, end: date) -> list[date]:
    anchor = payment.next_expected_date
    if anchor is None or not payment.active or not payment.confirmed:
        return []
    settings = payment.metadata_json or {}
    _, end_date, remaining = commitment_end(settings)
    if end_date:
        end = min(end, date.fromisoformat(end_date) + timedelta(days=1))
    calendar_monthly = is_calendar_monthly(payment)
    offset = 0
    result = []
    while remaining is None or offset < remaining:
        if offset == 0:
            due = anchor
        elif calendar_monthly:
            month = shift_month(anchor, offset)
            day = min(
                settings.get("anchor_day") or anchor.day, monthrange(month.year, month.month)[1]
            )
            due = month.replace(day=day)
        else:
            due = anchor + timedelta(days=offset * payment.cadence_days)
        if due >= end:
            break
        if due >= max(start, anchor):
            result.append(due)
        offset += 1
    return result


def _past_schedule_dates(payment: RecurringPayment, start: date) -> list[date]:
    anchor = payment.next_expected_date
    if not anchor or not payment.active:
        return []
    settings = payment.metadata_json or {}
    dates = []
    offset = 1
    while True:
        if is_calendar_monthly(payment):
            month = shift_month(anchor, -offset)
            due = month.replace(day=min(settings.get("anchor_day") or anchor.day, monthrange(month.year, month.month)[1]))
        else:
            due = anchor - timedelta(days=offset * payment.cadence_days)
        if due < start:
            return dates
        dates.append(due)
        offset += 1


def _money(value):
    return None if value is None else format(value, ".4f")


def category_path(category: Category | None, categories: dict[str, Category]) -> list[Category]:
    path = []
    seen = set()
    while category and category.id not in seen:
        seen.add(category.id)
        path.append(category)
        category = categories.get(category.parent_id)
    return list(reversed(path))


def default_living_categories(categories: dict[str, Category]) -> list[str]:
    return [
        category.id for category in categories.values()
        if tuple(node.name for node in category_path(category, categories))
        in {("Expenses", *path) for path in LIVING_COST_DEFAULT_PATHS}
    ]


def spending_category_group(
    transaction: Transaction, amount: Decimal, path: list[Category]
) -> str:
    if amount < 0 and transaction.classification_source != "refund_match":
        return "Unallocated credits"
    if len(path) >= 2 and path[0].name == "Expenses" and path[1].name in EXPENSE_GROUPS:
        return path[1].name
    return "Uncategorized"


def monthly_balance_summary(db: Session, month: date, today: date, forecast: dict) -> dict:
    accounts = list(db.scalars(select(Account).where(
        Account.is_owned.is_(True), Account.is_archived.is_(False),
    )))
    euro = [account for account in accounts if account.currency == "EUR"]
    current, known = portfolio_balance(db, euro, today, today)
    current_month = today.replace(day=1)
    month_end = shift_month(month, 1) - timedelta(days=1)
    closing = change = None
    closing_known = known
    horizon = (month.year - today.year) * 12 + month.month - today.month
    if month < current_month:
        closing, closing_known = portfolio_balance(db, euro, month_end, today)
    elif current is not None and known == len(euro) and horizon <= 24:
        change = ZERO
        for offset in range(horizon + 1):
            step = shift_month(current_month, offset)
            amounts = forecast if step == month else month_report(db, step, today)["forecast"]
            if amounts["remaining_income"] is None or amounts["remaining_expenses"] is None:
                change = None
                break
            change += Decimal(amounts["remaining_income"]) - Decimal(amounts["remaining_expenses"])
        if change is not None:
            closing = current + change
    return {
        "currency": "EUR",
        "current": _money(current),
        "current_known_accounts": known,
        "owned_accounts": len(euro),
        "other_currency_accounts": len(accounts) - len(euro),
        "month_end": _money(closing),
        "month_end_known_accounts": closing_known,
        "change_from_current": _money(change),
        "forecast_horizon_exceeded": horizon > 24,
    }


def month_report(
    db: Session, month: date, today: date, *,
    private: bool = False, spending_lookback_months: int | None = None,
    income_lookback_months: int | None = None, use_defaults: bool = False,
    include_commitment_names: bool = False,
    living_preview: dict | None = None,
    performance: dict | None = None,
) -> dict:
    end = shift_month(month, 1)
    first_history = shift_month(min(month, today.replace(day=1)), -12)
    plans = {
        row.month: row
        for row in db.scalars(
            select(MonthlyPlan).where(
                MonthlyPlan.month <= month
            )
        )
    }
    plan = plans.get(month)
    forecast_plan = None if use_defaults else plan
    defaults = db.get(MonthlyForecastDefaults, 1)
    categories = {c.id: c for c in db.scalars(select(Category))}
    default_income = defaults.income_override if defaults else None
    default_living = defaults.living_override if defaults else None
    default_categories = defaults.living_category_ids if defaults else default_living_categories(categories)
    default_income_window = defaults.income_lookback_months if defaults else 3
    default_spending_window = defaults.spending_lookback_months if defaults else 3
    income_set = bool(forecast_plan and (forecast_plan.income_override_set or forecast_plan.income_override is not None))
    living_set = bool(forecast_plan and (forecast_plan.living_override_set or forecast_plan.living_override is not None))
    categories_set = bool(forecast_plan and (forecast_plan.living_categories_set or forecast_plan.living_category_ids is not None))
    category_ids = forecast_plan.living_category_ids if categories_set else default_categories
    if living_preview is not None:
        category_ids = living_preview["category_ids"]
    month_income_window = forecast_plan.income_lookback_months if forecast_plan else None
    month_spending_window = forecast_plan.spending_lookback_months if forecast_plan else None
    payments = db.scalars(
        select(RecurringPayment)
        .where(
            RecurringPayment.currency == "EUR",
            RecurringPayment.confirmed.is_(True),
        )
        .order_by(RecurringPayment.id)
    ).all()
    allocations: dict[date, list[Transaction]] = defaultdict(list)
    by_id = {}
    for tx in db.scalars(
        select(Transaction)
        .options(
            selectinload(Transaction.category),
            selectinload(Transaction.merchant),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
        .where(
            Transaction.currency == "EUR",
            Transaction.is_finalized.is_(True),
            Transaction.posting_date >= first_history,
            Transaction.posting_date < min(end, today + timedelta(days=1)),
        )
    ):
        allocations[tx.posting_date.replace(day=1)].append(tx)
        by_id[tx.id] = tx

    matched: dict[str, dict[date, str]] = defaultdict(dict)
    recurring_ids = set()
    automatic_ids = set()
    for payment in payments:
        settings = payment.metadata_json or {}
        links = settings.get("matched_transactions") or {}
        for due, tx_id in links.items():
            tx = by_id.get(tx_id)
            if (
                tx
                and tx_id not in recurring_ids
                and cash_effect(tx) < 0
                and tx.transaction_type in {Kind.EXPENSE, Kind.FEE}
            ):
                recurring_ids.add(tx_id)
                matched[payment.id][date.fromisoformat(due)] = tx_id
                if tx_id in (settings.get("automatic_match_ids") or []):
                    automatic_ids.add(tx_id)
    def is_rent(tx: Transaction) -> bool:
        path = category_path(tx.category, categories)
        return (len(path) >= 2 and path[0].name == "Expenses" and path[1].name == RENT
                and not tx.splits)

    available = defaultdict(list)
    for tx in by_id.values():
        if (tx.id not in recurring_ids and tx.transaction_type in {Kind.EXPENSE, Kind.FEE}
                and cash_effect(tx) < 0):
            available[tx.posting_date].append(tx)

    claims = defaultdict(list)
    for payment in payments:
        settings = payment.metadata_json or {}
        if settings.get("automatic_matching") is False:
            continue
        links = matched[payment.id]
        explicit_rows = [by_id[tx_id] for tx_id in links.values()]
        merchants = {tx.merchant_id for tx in explicit_rows}
        merchant_id = payment.merchant_id or (next(iter(merchants)) if len(merchants) == 1 else None)
        accounts = {tx.account_id for tx in explicit_rows}
        rent_accounts = {
            tx.account_id for tx in explicit_rows
            if settings.get("kind") == "fixed_cost" and is_rent(tx)
            and -cash_effect(tx) == payment.expected_amount
        }
        kind = settings.get("kind")
        name = payment.display_name.strip().casefold()
        # A manually created installment has no implied payments before its first due date.
        dates = [] if kind == "installment" else _past_schedule_dates(payment, first_history - timedelta(days=3))
        dates += forecast_dates(payment, first_history, min(end + timedelta(days=3), today + timedelta(days=4)))
        for due in dates:
            if due in links:
                continue
            prior = [by_id[links[d]] for d in sorted(links, reverse=True) if d < due][:2]
            for offset in range(-3, 4):
                for tx in available.get(due + timedelta(days=offset), ()):
                    amount = -cash_effect(tx)
                    exact = amount == payment.expected_amount
                    same_merchant = bool(merchant_id and merchant_id == tx.merchant_id)
                    same_account = not accounts or tx.account_id in accounts
                    party = (tx.counterparty or "").strip().casefold()
                    # A processor may change merchant IDs. Require two independent linked
                    # bills at the same price and bank counterparty before accepting a new ID.
                    repeated = (
                        kind == "subscription" and bool(party) and len(prior) == 2
                        and prior[0].posting_date != prior[1].posting_date
                        and all(old.account_id == tx.account_id and -cash_effect(old) == amount
                                and (old.counterparty or "").strip().casefold() == party
                                for old in prior)
                    )
                    near = (kind in {"subscription", "installment"}
                            and abs(amount - payment.expected_amount) <= Decimal("0.01"))
                    named = (not merchant_id and len(name) >= 5 and name not in
                             {"payment", "subscription", "installment", "monthly", "recurring"}
                             and (party == name or tx.original_description.casefold().split()[:1] == [name]))
                    installment = (not merchant_id and kind == "installment" and not tx.splits
                                   and settings.get("category_id") and settings["category_id"] == tx.category_id
                                   and tx.category and tx.category.parent_id and not tx.category.children
                                   and tx.category.name.casefold() not in {"uncategorized", "other", "expenses"})
                    if ((same_account and same_merchant and (exact or near))
                            or repeated
                            or (exact and same_account and (named or installment))
                            or (exact and tx.account_id in rent_accounts and is_rent(tx))):
                        claims[tx.id].append((payment.id, due))
    occurrences = defaultdict(set)
    for tx_id, proposed in claims.items():
        for occurrence in proposed:
            occurrences[occurrence].add(tx_id)
    for tx_id, proposed in claims.items():
        if len(proposed) == 1 and len(occurrences[proposed[0]]) == 1:
            payment_id, due = proposed[0]
            matched[payment_id][due] = tx_id
            recurring_ids.add(tx_id)
            automatic_ids.add(tx_id)
    for tx in by_id.values():
        if tx.classification_source != "refund_match":
            continue
        original_id = (tx.classification_evidence or {}).get("original_transaction_id")
        if original_id in recurring_ids:
            recurring_ids.add(tx.id)

    bonuses, received = cashback_rows(
        payments, matched, by_id, month, end, today, forecast_dates, cash_effect,
        private or include_commitment_names,
    )
    recurring_ids.update(received)
    expected_cashback = sum((Decimal(row["amount"]) for row in bonuses if row["status"]=="expected"), ZERO)
    cutoff = min(month, today.replace(day=1))
    income_window = income_lookback_months or month_income_window or default_income_window
    spending_window = spending_lookback_months or month_spending_window or default_spending_window

    def baseline(window: int) -> tuple[list[date], str]:
        start = shift_month(cutoff, -window)
        confirmed = sorted(
            (key for key, row in plans.items() if row.coverage_confirmed and start <= key < cutoff),
            reverse=True,
        )
        if confirmed:
            return confirmed, "confirmed"
        # Transactions near both ends are a coverage signal.
        provisional = sorted(
            (key for key, rows in allocations.items()
             if start <= key < cutoff
             and min(tx.posting_date for tx in rows) < key + timedelta(days=5)
             and max(tx.posting_date for tx in rows) >= shift_month(key, 1) - timedelta(days=5)),
            reverse=True,
        )
        return provisional, "provisional" if provisional else "unavailable"

    income_history, income_baseline_source = baseline(income_window)
    history, baseline_source = baseline(spending_window)
    support_months, _ = baseline(max(3, spending_window))
    one_off_ids = {tx_id for row in plans.values() for tx_id in (row.one_off_transaction_ids or [])}
    for tx in by_id.values():
        merchant = tx.merchant.display_name if tx.merchant else None
        if any(AMAZON.search(text) for text in
               (merchant, tx.counterparty, tx.ultimate_creditor, tx.original_description) if text):
            one_off_ids.add(tx.id)
    for tx in by_id.values():
        if tx.classification_source == "refund_match":
            original_id = (tx.classification_evidence or {}).get("original_transaction_id")
            if original_id in one_off_ids:
                one_off_ids.add(tx.id)

    def spending_branch(path: list[Category]) -> tuple[str, ...]:
        # Measure the spending purpose across months, allowing shops within that purpose to vary.
        return tuple(node.id for node in path[:3]) if len(path) >= 2 and path[0].name == "Expenses" else ()

    activity = defaultdict(lambda: defaultdict(lambda: defaultdict(Decimal)))
    covered, _ = baseline(12)
    included = set(category_ids) if category_ids is not None else None
    selected_history = defaultdict(lambda: defaultdict(Decimal))
    activity_months = set(support_months) | {month}
    if living_preview is not None:
        activity_months.update(covered)
    for key in activity_months:
        for tx in allocations[key]:
            if tx.id not in recurring_ids and tx.id not in one_off_ids:
                for category, amount in spending_parts(tx):
                    path = category_path(category, categories)
                    branch = spending_branch(path)
                    if branch:
                        activity[branch][key][tx.posting_date.day] += amount
                        if living_preview is not None and key in covered and (
                            included is None or any(c.id in included for c in path)
                        ):
                            selected_history[key][branch] += amount
    regular_branches = {branch for branch, values in activity.items()
                        if regular_activity(values, support_months, month, 31)}
    baseline_allocations = defaultdict(Decimal)

    def eligible_living(tx: Transaction, path: list[Category]) -> bool:
        return tx.id not in one_off_ids and spending_branch(path) in regular_branches

    def selected_living(path: list[Category]) -> bool:
        return included is None or any(category.id in included for category in path)

    def variable_spending(rows: list[Transaction], evidence: dict | None = None) -> tuple[Decimal, Decimal]:
        living = other = ZERO
        for tx in rows:
            if tx.id in recurring_ids:
                continue
            for category, amount in spending_parts(tx):
                path = category_path(category, categories)
                eligible = eligible_living(tx, path)
                is_living = eligible and selected_living(path)
                if is_living:
                    living += amount
                else:
                    other += amount
                if evidence is not None:
                    if eligible:
                        baseline_allocations[tuple(c.id for c in path)] += amount
                    group = spending_category_group(tx, amount, path)
                    names = tuple(c.name for c in path[1:]) if group in EXPENSE_GROUPS else (group,)
                    evidence[is_living, names] += amount
        return living, other

    actual_rows = allocations[month]
    actual_income, net = period_totals(actual_rows)
    actual_living, _ = variable_spending(actual_rows)
    actual_recurring = sum(
        (value for tx in actual_rows if tx.id in recurring_ids for _, value in spending_parts(tx)),
        ZERO,
    )
    historic_income = {key: period_totals(allocations[key])[0] for key in income_history}
    income_baseline = sum(historic_income.values(), ZERO) / len(historic_income) if historic_income else None
    evidence_by_month = {key: defaultdict(Decimal) for key in history} if private else {}
    historical_spending = [variable_spending(allocations[key], evidence_by_month.get(key)) for key in history]
    evidence_keys = {key for values in evidence_by_month.values() for key in values}
    baseline_categories = []
    for is_living, path in sorted(evidence_keys, key=lambda key: (not key[0], key[1])):
        amounts = [evidence_by_month[key].get((is_living, path), ZERO) for key in history]
        baseline_categories.append({
            "path": list(path),
            "living": is_living,
            "monthly_net": [_money(amount) for amount in amounts],
            "average_net": _money(sum(amounts, ZERO) / len(history)),
        })
    living_baseline = None
    if history and len(support_months) >= 2:
        living_baseline = sum((living for living, _ in historical_spending), ZERO) / len(history)
    elif included is not None and not included:
        living_baseline = ZERO
    other_baseline = sum((other for _, other in historical_spending), ZERO) / len(history) if history else None
    income_override = forecast_plan.income_override if income_set else default_income
    living_override = forecast_plan.living_override if living_set else default_living
    if living_preview is not None:
        living_override = living_preview["override"]
    income_estimate = income_override if income_override is not None else income_baseline
    living_estimate = living_override if living_override is not None else living_baseline
    due_rows = []
    matched_rows = []
    commitments = []
    for index, payment in enumerate(payments, start=1):
        settings = payment.metadata_json or {}
        end_mode, end_date, remaining = commitment_end(settings)
        label = payment.display_name if private or include_commitment_names else f"Commitment {index}"
        if payment.active:
            commitments.append(
                {
                    "name": label,
                    "kind": settings.get("kind")
                    if settings.get("kind")
                    in {"fixed_cost", "subscription", "installment", "recurring"}
                    else "recurring",
                    "schedule": "calendar_monthly" if is_calendar_monthly(payment) else "days",
                    "cadence_days": payment.cadence_days,
                    "anchor_day": settings.get("anchor_day"),
                    "end_mode": end_mode,
                    "end_date": end_date,
                    "remaining_installments": remaining,
                    "amount": _money(payment.expected_amount),
                    "next_due": payment.next_expected_date.isoformat()
                    if payment.next_expected_date
                    else None,
                }
            )
        explicit_or_matched = {due for due, tx_id in matched[payment.id].items()
                               if month <= by_id[tx_id].posting_date < end}
        for due in sorted(set(forecast_dates(payment, month, end)) | explicit_or_matched):
            if due in matched[payment.id]:
                tx_id = matched[payment.id][due]
                if due not in explicit_or_matched:
                    continue
                matched_rows.append({
                    "name": label,
                    "due": due.isoformat(),
                    "amount": _money(-cash_effect(by_id[tx_id])),
                    "automatic": tx_id in automatic_ids,
                    **({"transaction_id": tx_id, "booked_date": by_id[tx_id].posting_date.isoformat()} if private else {}),
                    **({"scheduled_amount": _money(payment.expected_amount)}
                       if private and -cash_effect(by_id[tx_id]) != payment.expected_amount else {}),
                })
                continue
            due_rows.append(
                {
                    "name": label,
                    "due": due.isoformat(),
                    "amount": _money(payment.expected_amount),
                    "overdue": due < today,
                    **({"ambiguous": bool(occurrences.get((payment.id, due)))} if private else {}),
                }
            )
    planned = plan.planned_one_off if plan else ZERO
    due_total = sum((Decimal(row["amount"]) for row in due_rows), ZERO)
    past = end <= today
    extra_income = (
        max(ZERO, income_estimate - actual_income) if income_estimate is not None else None
    )
    extra_living = (
        max(ZERO, living_estimate - max(ZERO, actual_living))
        if living_estimate is not None
        else None
    )
    living_detail = None
    if not past and history and (performance is not None or (
        living_override is None and living_baseline is not None and regular_branches
    )):
        series = defaultdict(lambda: defaultdict(lambda: defaultdict(float)))
        for key in set(covered) | set(history) | {month}:
            for tx in allocations[key]:
                if tx.id in recurring_ids or tx.id in one_off_ids:
                    continue
                for category, amount in spending_parts(tx):
                    path = category_path(category, categories)
                    if selected_living(path) and spending_branch(path):
                        branch = tuple(c.name for c in path[1:3])
                        series[branch][key][tx.posting_date.day] += float(amount)
        active = {tuple(categories[c].name for c in branch[1:]) for branch in regular_branches}
        latest = max((tx.posting_date for tx in actual_rows), default=None)
        # A short gap can just mean no purchases. After a full week without
        # any bookings, include the unobserved days until the next import.
        through = today if latest and (today - latest).days < 7 else latest
        if performance is not None and series:
            day = performance["day"]
            visible = {key for key, values in series.items()
                       if regular_activity(values, support_months, month, day)}
            forecast_living(month, month.replace(day=day) if day else None, history,
                            covered, spending_window, series, visible, performance)
        if series and (included is None or included) and living_override is None and regular_branches:
            extra_living, living_detail = forecast_living(
                month, through, history, covered, spending_window, series, active,
            )
            living_estimate = actual_living + extra_living
            living_detail["latest_booking"] = latest.isoformat() if latest else None
            living_detail["stale"] = bool(through and through < today)
    expected_income = (
        actual_income
        if past
        else (actual_income + extra_income if extra_income is not None else None)
    )
    expected_cost = (
        net
        if past
        else (net + extra_living + due_total + planned - expected_cashback if extra_living is not None else None)
    )

    breakdown = defaultdict(Decimal)
    category_transactions = defaultdict(set)
    transaction_parts = defaultdict(list)
    priority_totals = dict.fromkeys(("essential", "reducible", "unspecified"), ZERO)
    aliases = {key: index for index, key in enumerate(sorted(categories), start=1)}
    gross = credits = unknown = ZERO
    for tx in actual_rows:
        for category, amount in spending_parts(tx):
            path = category_path(category, categories)
            if amount < 0:
                credits -= amount
            else:
                gross += amount
            group = spending_category_group(tx, amount, path)
            essential = next(
                (node.is_essential for node in reversed(path[1:]) if node.is_essential is not None),
                None,
            ) if group in EXPENSE_GROUPS else None
            priority = "unspecified" if essential is None else "essential" if essential else "reducible"
            priority_totals[priority] += amount
            if group in EXPENSE_GROUPS:
                key = tuple(
                    node.name if private or pos == 0 else f"Subcategory {aliases[node.id]}"
                    for pos, node in enumerate(path[1:])
                )
            else:
                key = (group,)
                if group == "Uncategorized":
                    unknown += max(ZERO, amount)
            breakdown[key] += amount
            category_transactions[key].add(tx.id)
            if private:
                bucket = "commitments" if tx.id in recurring_ids else (
                    "living" if eligible_living(tx, path) and selected_living(path) else "other"
                )
                transaction_parts[tx.id].append({"path": list(key), "net": _money(amount),
                                                "bucket": bucket, "priority": priority})
    rollups = defaultdict(Decimal)
    rollup_transactions = defaultdict(set)
    for path, amount in breakdown.items():
        for length in range(1, len(path) + 1):
            rollups[path[:length]] += amount
            rollup_transactions[path[:length]].update(category_transactions[path])
    return {
        "version": 1,
        "month": month.strftime("%Y-%m"),
        "currency": "EUR",
        "scope": "All imported accounts, finalized EUR entries only",
        "actual": {
            "income": _money(actual_income),
            "gross": _money(gross),
            "credits": _money(credits),
            "net": _money(net),
            "surplus": _money(actual_income - net),
            "living": _money(actual_living),
            "recurring": _money(actual_recurring),
            "other_expenses": _money(net - actual_living - actual_recurring),
        },
        "assumptions": {
            "income_override": _money(income_override),
            "living_override": _money(living_override),
            "planned_one_off": _money(planned),
            "coverage_confirmed": bool(plan and plan.coverage_confirmed),
            "baseline_months": [key.strftime("%Y-%m") for key in history],
            "baseline_source": baseline_source,
            "income_lookback_months": income_window,
            "spending_lookback_months": spending_window,
            "income_baseline_months": [key.strftime("%Y-%m") for key in income_history],
            "income_baseline_source": income_baseline_source,
            "income_estimate": _money(income_estimate),
            "income_historical_average": _money(income_baseline),
            "living_estimate": _money(living_estimate),
            "other_spending_estimate": _money(other_baseline),
            **(
                {
                    "living_category_ids": category_ids,
                    "living_category_paths": [
                        [item.name for item in category_path(categories[category_id], categories)
                         if item.name != "Expenses"]
                        for category_id in (category_ids or [])
                        if category_id in categories
                    ],
                    "forecast_defaults": {
                        "income_override": _money(default_income), "living_override": _money(default_living),
                        "living_category_ids": default_categories, "income_lookback_months": default_income_window,
                        "spending_lookback_months": default_spending_window,
                    },
                    "inherit_income_override": not income_set,
                    "inherit_living_override": not living_set,
                    "month_income_lookback_months": month_income_window,
                    "month_spending_lookback_months": month_spending_window,
                    "living_baseline_allocations": [
                        {"category_ids": list(path), "net": _money(total)}
                        for path, total in baseline_allocations.items()
                    ],
                    "living_support_months": len(support_months),
                    "inherit_living_categories": not categories_set,
                    "one_off_transaction_ids": plan.one_off_transaction_ids if plan else None,
                }
                if private
                else {}
            ),
        },
        "forecast": {
            "closed_month": past,
            "income": _money(expected_income),
            "expenses": _money(expected_cost),
            "remaining_income": _money(ZERO if past else extra_income),
            "remaining_expenses": _money(
                ZERO if past else expected_cost - net if expected_cost is not None else None
            ),
            "surplus": _money(expected_income - expected_cost)
            if expected_income is not None and expected_cost is not None
            else None,
            "scheduled_expenses": _money(due_total if not past else ZERO),
            "remaining_cashback": _money(expected_cashback),
            **({"cashbacks": bonuses} if private or include_commitment_names else {}),
            "remaining_living": _money(ZERO if past else extra_living),
            **({"window_comparison": compare_windows(
                covered, selected_history, activity, spending_window,
                {branch: [categories[c].name for c in branch[1:]]
                 for rows in selected_history.values() for branch in rows},
            )} if living_preview is not None and private else {}),
            **({"living_detail": living_detail} if private and living_detail else {}),
            "remaining_other": _money(ZERO),
            "due": sorted(due_rows, key=lambda row: row["due"]) if not past else [],
            "matched": sorted(matched_rows, key=lambda row: row["due"]),
            **({
                "baseline_categories": baseline_categories,
                "income_history": {
                    key.strftime("%Y-%m"): _money(amount) for key, amount in historic_income.items()
                },
            } if private else {}),
        },
        "categories": [
            {
                "path": list(path),
                "net": _money(amount),
                "share_of_net_percent": _money(amount * 100 / net) if net > 0 else None,
            }
            for path, amount in sorted(breakdown.items())
        ],
        "category_tree": [
            {
                "path": list(path),
                "net": _money(amount),
                "direct_net": _money(breakdown.get(path, ZERO)),
                "transaction_count": len(rollup_transactions[path]),
                "share_of_net_percent": _money(amount * 100 / net) if net > 0 else None,
            }
            for path, amount in sorted(rollups.items())
        ],
        "commitments": commitments,
        "spending_priority_net": {key: _money(value) for key, value in priority_totals.items()},
        "uncategorized_gross": _money(unknown),
        "categorized_gross_percent": _money((gross - unknown) * 100 / gross) if gross else None,
        **(
            {
                "transactions": [
                    {
                        "id": tx.id,
                        "date": tx.posting_date.isoformat(),
                        "description": tx.original_description,
                        "merchant_name": tx.merchant.display_name if tx.merchant else None,
                        "refund_of": (tx.classification_evidence or {}).get("original_transaction_id")
                        if tx.classification_source == "refund_match" else None,
                        "amount": _money(cash_effect(tx)),
                        "type": tx.transaction_type.value,
                        "allocations": transaction_parts[tx.id],
                    }
                    for tx in actual_rows
                    if spending_parts(tx) or tx.transaction_type == Kind.INCOME
                ]
            }
            if private
            else {}
        ),
    }
