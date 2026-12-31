from __future__ import annotations

import hashlib
import re
import shutil
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime, timedelta
from decimal import ROUND_CEILING, Decimal
from pathlib import Path
from statistics import median
from threading import Lock
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from .services.insights import answer, insights
from .services.cashback import cashback_suggestions
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from .config import get_settings
from .db import get_db
from .importers import parse_file
from .models import (
    Account,
    Budget,
    Category,
    CategoryRule,
    ImportBatch,
    ImportStatus,
    Institution,
    Merchant,
    MLCluster,
    MLClusterMember,
    MLModelRun,
    MonthlyBudgetLimit,
    MonthlyForecastDefaults,
    MonthlyPlan,
    RecurringPayment,
    ReviewStatus,
    RuleMatchField,
    SavingsGoal,
    Transaction,
    TransactionReview,
    TransactionSplit,
    TransactionStatus,
    TransactionType,
    TransferLink,
    WhatIfExpense,
    utcnow,
)
from .schemas import (
    AccountCreate,
    BudgetUpsert,
    BulkTransactionUpdate,
    CategoryCreate,
    CategoryMerge,
    CategoryRuleCreate,
    CategoryRuleUpdate,
    CategoryUpdate,
    CommitmentScheduleInput,
    ForecastDefaultsInput,
    MerchantCategoryAssignment,
    MonthlyBudgetLimitInput,
    MonthlyPlanInput,
    ReclassifyRequest,
    RecurringPaymentCreate,
    RecurringPaymentUpdate,
    ReviewResolution,
    SavingsGoalCreate,
    SavingsGoalUpdate,
    SplitRequest,
    TransactionUpdate,
    WhatIfExpenseInput,
    WhatIfExpenseOut,
    WhatIfExpenseToggle,
)
from .seed import seed_categories
from .services.account_balances import ledger_balance, statement_balances
from .services.categorization import (
    classify_transaction,
    is_multi_category_merchant,
    merchant_profile,
)
from .services.forecast_performance import after_import, performance
from .services.imports import confirm_batch, create_preview
from .services.category_review import category_reviews
from .services.purchase_evidence import purchase_path
from .taxonomy import ensure_category_path
from .services.monthly import cash_effect as _cash_effect
from .services.recurring_billing import monthly_billing_series
from .services.monthly import category_path, commitment_end, is_calendar_monthly, month_report, monthly_balance_summary, shift_month, spending_category_group
from .services.monthly import period_totals as _period_totals
from .services.monthly import spending_parts as _spending_parts
from .services.spending_classifier import (
    DetailModelUnavailable,
    SpendingReviewGroup,
    classify_existing_spending,
    spending_review_members,
)
from .services.what_if import scenario_months
from .taxonomy import CLOTHING, DINING, EDUCATION, EXPENSE_GROUPS, FINANCIAL_SERVICES, HEALTH, INSURANCE, LEISURE, RENT, RENTAL_DEPOSIT, category_alias

router = APIRouter(prefix="/api")
Db = Annotated[Session, Depends(get_db)]
_local_classification_lock = Lock()


@router.post("/ml/classify")
def classify_with_local_model(db: Db) -> dict[str, int]:
    if get_settings().classification_mode != "local_ml":
        raise HTTPException(409, "Local model classification is disabled in this installation.")
    if not _local_classification_lock.acquire(blocking=False):
        raise HTTPException(409, "Local classification is already running.")
    try:
        result = classify_existing_spending(db)
        db.commit()
        return result
    except DetailModelUnavailable as error:
        db.rollback()
        raise HTTPException(503, str(error)) from error
    except Exception:
        db.rollback()
        raise
    finally:
        _local_classification_lock.release()


@router.get("/ml/status")
def ml_status(db: Db) -> dict[str, Any]:
    if get_settings().classification_mode == "local_ml":
        detail_run = db.scalar(
            select(MLModelRun)
            .where(MLModelRun.config_json["kind"].as_string() == "spending_details",
                   MLModelRun.status == "completed")
            .order_by(MLModelRun.created_at.desc())
            .limit(1)
        )
        return {
            "status": detail_run.status if detail_run else "not_run",
            "mode": "local_ml",
            "metrics": detail_run.metrics_json if detail_run else {},
            "suggestion_groups": [],
        }
    run = db.scalar(
        select(MLModelRun)
        .where(func.coalesce(MLModelRun.config_json["kind"].as_string(), "") != "spending_details")
        .order_by(MLModelRun.started_at.desc(), MLModelRun.created_at.desc())
    )
    if run is None:
        return {
            "status": "not_run",
            "mode": get_settings().classification_mode,
            "metrics": {},
            "suggestion_groups": [],
        }
    rows = db.execute(
        select(MLClusterMember, Transaction, Category, MLCluster)
        .join(Transaction, Transaction.id == MLClusterMember.transaction_id)
        .outerjoin(Category, Category.id == MLClusterMember.suggested_category_id)
        .outerjoin(MLCluster, MLCluster.id == MLClusterMember.cluster_id)
        .where(
            MLClusterMember.run_id == run.id,
            MLClusterMember.decision.in_({"suggested", "student_suggested"}),
        )
        .order_by(MLClusterMember.confidence.desc(), Transaction.posting_date.desc())
    ).all()
    categories = {category.id: category for category in db.scalars(select(Category))}

    def category_path(category: Category | None) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        current = category
        while current and current.id not in seen:
            seen.add(current.id)
            result.append(current.name)
            current = categories.get(current.parent_id) if current.parent_id else None
        return list(reversed(result))

    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for member, transaction, category, cluster in rows:
        is_student = member.decision == "student_suggested"
        path = category_path(category) if category else (cluster.category_path if cluster else [])
        key = (
            f"student:{member.suggested_category_id}"
            if is_student
            else (member.cluster_id or f"suggested:{member.suggested_category_id}")
        )
        group = grouped.setdefault(
            f"{transaction.currency}:{key}",
            {
                "id": key,
                "category_id": member.suggested_category_id,
                "category": category.name if category else (path[-1] if path else "Unknown"),
                "path": path or ([category.name] if category else []),
                "confidence": float(member.confidence or 0),
                "decision": member.decision,
                "explanation": (
                    "Student model suggestion"
                    if is_student
                    else (cluster.explanation if cluster else "Local model suggestion")
                ),
                "transactions": [],
            },
        )
        group["confidence"] = max(group["confidence"], float(member.confidence or 0))
        group["transactions"].append(
            {
                "id": transaction.id,
                "date": transaction.posting_date.isoformat(),
                "description": transaction.original_description,
                "counterparty": transaction.counterparty,
                "amount": _money(transaction.amount),
                "currency": transaction.currency,
            }
        )
    total = db.scalar(select(func.count()).select_from(Transaction)) or 0
    unknown = (
        db.scalar(
            select(func.count())
            .select_from(Transaction)
            .outerjoin(Category)
            .where(or_(Transaction.category_id.is_(None), Category.name == "Uncategorized"))
        )
        or 0
    )
    metrics = dict(run.metrics_json or {})
    metrics["coverage"] = {
        "total_transactions": total,
        "categorized_transactions": total - unknown,
        "uncategorized_transactions": unknown,
    }
    return {
        "id": run.id,
        "status": run.status,
        "started_at": run.started_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
        "metrics": metrics,
        "mode": get_settings().classification_mode,
        "suggestion_groups": list(grouped.values()),
    }


def _money(value: Decimal | None) -> str | None:
    return format(value, ".4f") if value is not None else None


def _sync_version(row) -> str | None:
    if row.updated_at is None or row.id is None:
        return None
    parts = [row.id, row.updated_at.replace(tzinfo=None)]
    if isinstance(row, Transaction):
        parts.extend(sorted((s.id, s.category_id, str(s.amount), s.memo) for s in row.splits))
    return hashlib.sha256(repr(parts).encode()).hexdigest()


def _transaction_out(transaction: Transaction) -> dict[str, Any]:
    profile = merchant_profile(transaction.merchant)
    return {
        "id": transaction.id,
        "sync_version": _sync_version(transaction),
        "account_id": transaction.account_id,
        "account_name": transaction.account.name,
        "institution": transaction.account.institution.value,
        "posting_date": transaction.posting_date.isoformat(),
        "transaction_date": transaction.transaction_date.isoformat()
        if transaction.transaction_date
        else None,
        "amount": _money(transaction.amount),
        "fee_amount": _money(transaction.fee_amount),
        "cash_effect": _money(_cash_effect(transaction)),
        "currency": transaction.currency,
        "description": transaction.original_description,
        "user_note": transaction.user_note,
        "counterparty": transaction.counterparty,
        "ultimate_creditor": transaction.ultimate_creditor,
        "status": transaction.status.value,
        "transaction_type": transaction.transaction_type.value,
        "category_id": transaction.category_id,
        "category_name": transaction.category.name if transaction.category else None,
        "category_color": transaction.category.color if transaction.category else None,
        "merchant_name": transaction.merchant.display_name if transaction.merchant else None,
        "merchant_id": transaction.merchant_id,
        "merchant_profile": profile,
        "tags": transaction.tags,
        "is_finalized": transaction.is_finalized,
        "needs_review": transaction.needs_review,
        "classification_confidence": _money(transaction.classification_confidence),
        "classification_source": transaction.classification_source,
        "classification_explanation": transaction.classification_explanation,
        "classification_evidence": transaction.classification_evidence,
        "balance_after": _money(transaction.balance_after),
        "splits": [
            {
                "id": split.id,
                "category_id": split.category_id,
                "category_name": split.category.name,
                "amount": _money(split.amount),
                "memo": split.memo,
            }
            for split in transaction.splits
        ],
    }


def _transaction_options():
    return (
        selectinload(Transaction.account),
        selectinload(Transaction.category),
        selectinload(Transaction.merchant),
        selectinload(Transaction.splits).selectinload(TransactionSplit.category),
    )


def _month_start(value: str | None) -> date:
    if value is None:
        today = date.today()
        return today.replace(day=1)
    try:
        parsed = datetime.strptime(value, "%Y-%m").date()
    except ValueError as exc:
        raise HTTPException(422, "month must use YYYY-MM") from exc
    return parsed.replace(day=1)


def _next_month(value: date) -> date:
    return (value.replace(day=28) + timedelta(days=4)).replace(day=1)


def _finalized_between(db: Session, start: date, end: date) -> list[Transaction]:
    return db.scalars(
        select(Transaction)
        .options(*_transaction_options())
        .where(
            Transaction.is_finalized.is_(True),
            Transaction.posting_date >= start,
            Transaction.posting_date < end,
        )
    ).all()


@router.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/insights")
def financial_insights(db: Db, month: str | None = None):
    start = _month_start(month)
    today = date.today()
    if start.year < 3 or start > today:
        raise HTTPException(422, "Select a current or earlier month.")
    return insights(db, start, today)


class InsightQuestion(BaseModel):
    month: str
    question: str = Field(min_length=1, max_length=400)
    use_model: bool = False


@router.post("/insights/ask")
def ask_insights(db: Db, payload: InsightQuestion):
    report = financial_insights(db, payload.month)
    result = answer(report, payload.question, payload.use_model)
    facts = {card["id"]: card["text"] for card in report["cards"]}
    return {**result, "facts": [facts[key] for key in result["ids"]]}


@router.get("/forecast-performance")
def forecast_performance(db: Db, month: str | None = None, day: int = 0):
    if day not in (0, 1, 7, 14, 21):
        raise HTTPException(422, "Invalid checkpoint")
    return performance(db, _month_start(month), date.today(), day)


@router.get("/monthly-plan")
def get_monthly_plan(
    db: Db, month: str | None = None, spending_lookback_months: int | None = Query(None, ge=1, le=12),
    income_lookback_months: int | None = Query(None, ge=1, le=12),
) -> dict[str, Any]:
    start = _month_start(month)
    today = date.today()
    report = month_report(
        db, start, today, private=True, spending_lookback_months=spending_lookback_months,
        income_lookback_months=income_lookback_months,
    )
    report["account_balance"] = monthly_balance_summary(db, start, today, report["forecast"])
    return report


@router.get("/what-if")
def get_what_if(db: Db, month: str | None = None, months: int = Query(6, ge=1, le=12)):
    today = date.today()
    start = _month_start(month) if month else today.replace(day=1)
    if not 2 <= start.year <= 9998:
        raise HTTPException(422, "Choose a month between years 0002 and 9998.")
    expenses = list(db.scalars(
        select(WhatIfExpense).order_by(WhatIfExpense.first_payment, WhatIfExpense.name, WhatIfExpense.id)
    ))
    return {
        "expenses": [WhatIfExpenseOut.model_validate(item) for item in expenses],
        "months": scenario_months(db, expenses, start, today, months),
    }


def _what_if_expense(db: Session, expense_id: str) -> WhatIfExpense:
    item = db.get(WhatIfExpense, expense_id)
    if item is None:
        raise HTTPException(404, "Scenario expense not found.")
    return item


@router.post("/what-if", response_model=WhatIfExpenseOut, status_code=201)
def create_what_if(payload: WhatIfExpenseInput, db: Db):
    item = WhatIfExpense(**payload.model_dump())
    db.add(item)
    db.flush()
    return item


@router.put("/what-if/{expense_id}", response_model=WhatIfExpenseOut)
def update_what_if(expense_id: str, payload: WhatIfExpenseInput, db: Db):
    item = _what_if_expense(db, expense_id)
    for key, value in payload.model_dump().items():
        setattr(item, key, value)
    return item


@router.patch("/what-if/{expense_id}", response_model=WhatIfExpenseOut)
def toggle_what_if(expense_id: str, payload: WhatIfExpenseToggle, db: Db):
    item = _what_if_expense(db, expense_id)
    item.enabled = payload.enabled
    return item


@router.delete("/what-if/{expense_id}", status_code=204)
def delete_what_if(expense_id: str, db: Db):
    db.delete(_what_if_expense(db, expense_id))


@router.get("/forecast-settings")
def get_forecast_settings(
    db: Db, spending_lookback_months: int | None = Query(None, ge=1, le=12),
    income_lookback_months: int | None = Query(None, ge=1, le=12),
) -> dict[str, Any]:
    today = date.today()
    return month_report(
        db, today.replace(day=1), today, private=True, use_defaults=True,
        spending_lookback_months=spending_lookback_months, income_lookback_months=income_lookback_months,
    )


def _validate_living_categories(db: Session, category_ids: list[str] | None) -> None:
    for category_id in category_ids or []:
        if db.get(Category, category_id) is None:
            raise HTTPException(422, "Unknown living expense category")


class LivingPreview(BaseModel):
    month: str
    defaults: bool = False
    category_ids: list[str] | None
    override: Decimal | None = Field(default=None, ge=0, max_digits=18, decimal_places=4)
    window: int = Field(ge=1, le=12)


@router.post("/forecast-settings/living-preview")
def preview_living(payload: LivingPreview, db: Db) -> dict[str, Any]:
    _validate_living_categories(db, payload.category_ids)
    today = date.today()
    start = _month_start(payload.month)
    report = month_report(
        db, start, today, private=True,
        spending_lookback_months=payload.window, living_preview=payload.model_dump(),
    )
    forecast = report["forecast"]
    spent = Decimal(report["actual"]["living"])
    remaining = forecast["remaining_living"]
    following = None
    if payload.defaults and start == today.replace(day=1):
        upcoming = month_report(
            db, shift_month(start, 1), today, use_defaults=True,
            spending_lookback_months=payload.window, living_preview=payload.model_dump(),
        )
        following = {"month": upcoming["month"], "total": upcoming["forecast"]["remaining_living"]}
    return {
        "following": following,
        "booked": _money(spent), "remaining": remaining,
        "total": _money(spent + Decimal(remaining)) if remaining is not None else None,
        "closed": forecast["closed_month"], "comparison": forecast["window_comparison"],
        "detail": forecast.get("living_detail"),
        "months": report["assumptions"]["baseline_months"],
    }


@router.put("/forecast-settings")
def save_forecast_settings(payload: ForecastDefaultsInput, db: Db) -> dict[str, Any]:
    _validate_living_categories(db, payload.living_category_ids)
    row = db.get(MonthlyForecastDefaults, 1)
    if row is None:
        row = MonthlyForecastDefaults(id=1)
        db.add(row)
    for key, value in payload.model_dump().items():
        setattr(row, key, value)
    db.flush()
    today = date.today()
    return month_report(db, today.replace(day=1), today, private=True, use_defaults=True)


@router.put("/monthly-plan/{month}")
def save_monthly_plan(month: str, payload: MonthlyPlanInput, db: Db) -> dict[str, Any]:
    start = _month_start(month)
    if payload.coverage_confirmed and shift_month(start, 1) > date.today():
        raise HTTPException(422, "Only a closed month can be marked complete")
    _validate_living_categories(db, payload.living_category_ids)
    for tx_id in payload.one_off_transaction_ids or []:
        tx = db.get(Transaction, tx_id)
        if (
            tx is None
            or not tx.is_finalized
            or tx.currency != "EUR"
            or tx.posting_date.replace(day=1) != start
            or tx.transaction_type not in {TransactionType.EXPENSE, TransactionType.FEE}
        ):
            raise HTTPException(
                422, "One-off exclusions must be finalized EUR expenses in this month"
            )
    row = db.get(MonthlyPlan, start)
    if row is None:
        row = MonthlyPlan(month=start)
        db.add(row)
    if payload.inherit_living_categories is True:
        row.living_categories_set = False
        row.living_category_ids = None
    elif "living_category_ids" in payload.model_fields_set:
        row.living_categories_set = True
        row.living_category_ids = payload.living_category_ids
    for field in ("income_override", "living_override"):
        if getattr(payload, f"inherit_{field}") is True:
            setattr(row, f"{field}_set", False)
            setattr(row, field, None)
        elif field in payload.model_fields_set:
            setattr(row, f"{field}_set", True)
            setattr(row, field, getattr(payload, field))
    for key, value in payload.model_dump(exclude_unset=True, exclude={
        "living_category_ids", "inherit_living_categories", "income_override", "living_override",
        "inherit_income_override", "inherit_living_override",
    }).items():
        setattr(row, key, value)
    db.flush()
    return get_monthly_plan(db, month, None, None)


@router.get("/monthly-report/export")
def export_monthly_report(
    db: Db, month: str, through: str | None = None, include_details: bool = False
):
    start, last = _month_start(month), _month_start(through or month)
    span = (last.year - start.year) * 12 + last.month - start.month
    if not 0 <= span < 24:
        raise HTTPException(422, "Select an ordered range of up to 24 months")
    filename = f"ledgerly-{start:%Y-%m}-{last:%Y-%m}.json"
    return JSONResponse(
        {
            "version": 1,
            "months": [
                month_report(db, shift_month(start, i), date.today(), private=include_details)
                for i in range(span + 1)
            ],
        },
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.put("/recurring-payments/{payment_id}/schedule")
def save_commitment_schedule(payment_id: str, payload: CommitmentScheduleInput, db: Db):
    payment = db.get(RecurringPayment, payment_id)
    if payment is None:
        raise HTTPException(404, "Recurring payment not found")
    if payload.end_mode == "date" and payload.end_date is None:
        raise HTTPException(422, "An end date is required")
    if payload.end_mode == "installments" and payload.remaining_installments is None:
        raise HTTPException(422, "Enter the number of remaining installments")
    if payload.category_id and db.get(Category, payload.category_id) is None:
        raise HTTPException(422, "Unknown category")
    links = list(payload.matched_transactions.values())
    if len(set(links)) != len(links):
        raise HTTPException(422, "A transaction can match only one occurrence")
    other_ids = {
        tx_id
        for other in db.scalars(select(RecurringPayment).where(RecurringPayment.id != payment_id))
        for tx_id in (other.metadata_json or {}).get("matched_transactions", {}).values()
    }
    for tx_id in links:
        tx = db.get(Transaction, tx_id)
        if (
            tx is None
            or tx_id in other_ids
            or not tx.is_finalized
            or tx.currency != payment.currency
            or tx.transaction_type not in {TransactionType.EXPENSE, TransactionType.FEE}
            or _cash_effect(tx) >= 0
        ):
            raise HTTPException(422, "Match a unique finalized expense in the commitment currency")
    base_fields = {"display_name", "next_expected_date", "expected_amount", "cadence_days", "active"}
    for key, value in payload.model_dump(include=base_fields, exclude_unset=True).items():
        if key == "next_expected_date" or value is not None:
            setattr(payment, key, value)
    settings = {
        **(payment.metadata_json or {}),
        **payload.model_dump(mode="json", exclude=base_fields),
    }
    if "cashback" not in payload.model_fields_set:
        settings["cashback"] = (payment.metadata_json or {}).get("cashback")
    if payload.end_mode != "installments":
        settings["remaining_installments"] = None
        settings.pop("total_installments", None)
    if payload.end_mode != "date":
        settings["end_date"] = None
    payment.metadata_json = settings
    db.flush()
    return _recurring_out(payment)


@router.get("/dashboard/overview")
def dashboard_overview(db: Db, month: str | None = None) -> dict[str, Any]:
    start = _month_start(month)
    end = _next_month(start)
    transactions = [
        tx for tx in _finalized_between(db, start, end)
        if tx.currency == "EUR" and tx.posting_date <= date.today()
    ]
    monthly_income, monthly_expenses = _period_totals(transactions)
    net_cash_flow = monthly_income - monthly_expenses
    savings_rate = (net_cash_flow / monthly_income * Decimal("100")) if monthly_income else None
    total_assets = sum(
        (
            account.current_balance or Decimal("0")
            for account in db.scalars(
                select(Account).where(Account.is_archived.is_(False), Account.currency == "EUR")
            ).all()
        ),
        Decimal("0"),
    )

    budgets = db.scalars(select(Budget).where(Budget.month == start)).all()
    budget_total = sum((budget.amount for budget in budgets), Decimal("0"))
    budget_spent = Decimal("0")
    for transaction in transactions:
        if transaction.transaction_type in {TransactionType.EXPENSE, TransactionType.FEE}:
            budget_spent += max(Decimal("0"), -_cash_effect(transaction))

    category_amounts: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    category_meta: dict[str, tuple[str, str]] = {}
    category_map = {item.id: item for item in db.scalars(select(Category)).all()}

    for transaction in transactions:
        for category, amount in _spending_parts(transaction):
            path = category_path(category, category_map)
            group = spending_category_group(transaction, amount, path)
            top_category = path[1] if group in EXPENSE_GROUPS else None
            key = top_category.id if top_category else group.casefold().replace(" ", "-")
            category_amounts[key] += amount
            category_meta[key] = (
                group,
                top_category.color if top_category else "#94a3b8",
            )

    recent = db.scalars(
        select(Transaction)
        .options(*_transaction_options())
        .order_by(Transaction.posting_date.desc(), Transaction.created_at.desc())
        .limit(8)
    ).all()
    trend = []
    cursor = start
    for _ in range(6):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
    for _ in range(6):
        cursor_end = _next_month(cursor)
        trend_income, trend_expense = _period_totals(
            [tx for tx in _finalized_between(db, cursor, cursor_end) if tx.currency == "EUR"]
        )
        trend.append(
            {
                "month": cursor.isoformat(),
                "income": _money(trend_income),
                "expenses": _money(trend_expense),
            }
        )
        cursor = cursor_end

    return {
        "month": start.strftime("%Y-%m"),
        "currency": "EUR",
        "total_assets": _money(total_assets),
        "monthly_income": _money(monthly_income),
        "monthly_expenses": _money(monthly_expenses),
        "net_cash_flow": _money(net_cash_flow),
        "savings_rate": _money(savings_rate),
        "budget_spent": _money(budget_spent),
        "budget_total": _money(budget_total),
        "recent_transactions": [_transaction_out(transaction) for transaction in recent],
        "spending_by_category": [
            {
                "category_id": key,
                "category": category_meta.get(key, ("Uncategorized", "#94a3b8"))[0],
                "color": category_meta.get(key, ("Uncategorized", "#94a3b8"))[1],
                "amount": _money(amount),
            }
            for key, amount in sorted(
                category_amounts.items(), key=lambda item: item[1], reverse=True
            )
        ],
        "income_vs_expenses": trend,
    }


@router.get("/transactions")
def list_transactions(
    db: Db,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    search: str | None = None,
    account_id: str | None = None,
    merchant_id: str | None = None,
    category_id: str | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
    transaction_type: TransactionType | None = None,
    status_filter: TransactionStatus | None = Query(None, alias="status"),
    needs_review: bool | None = None,
    spending_tree: bool = False,
    transaction_id: str | None = None,
    classification_gap: SpendingReviewGroup | None = None,
    sort_by: Literal["date", "merchant", "account", "category", "status", "amount"] = "date",
    sort_direction: Literal["asc", "desc"] = "desc",
) -> dict[str, Any]:
    conditions = []
    uncategorized_view = False
    if transaction_id:
        conditions.append(Transaction.id == transaction_id)
    if classification_gap:
        conditions.append(Transaction.id.in_(spending_review_members(db).get(classification_gap, set())))
    if search:
        term = f"%{search.strip()}%"
        conditions.append(
            or_(
                Transaction.original_description.ilike(term),
                Transaction.user_note.ilike(term),
                Transaction.counterparty.ilike(term),
                Transaction.ultimate_creditor.ilike(term),
            )
        )
    if account_id:
        conditions.append(Transaction.account_id == account_id)
    if merchant_id:
        conditions.append(Transaction.merchant_id == merchant_id)
    if category_id and spending_tree:
        categories = db.scalars(select(Category)).all()
        uncategorized_view = any(c.id == category_id and c.name == "Uncategorized" for c in categories)
        _, members, _ = _spending_tree_data(db, categories)
        conditions.append(Transaction.id.in_(members.get(category_id, set())))
    elif category_id:
        categories = db.scalars(select(Category)).all()
        family = _category_family_ids(categories, category_id)
        direct_match = Transaction.category_id.in_(family)
        if any(
            category.id in family and category.name == "Uncategorized" for category in categories
        ):
            direct_match = or_(direct_match, Transaction.category_id.is_(None))
        conditions.append(
            or_(
                Transaction.splits.any(TransactionSplit.category_id.in_(family)),
                ~Transaction.splits.any() & direct_match,
            )
        )
    if date_from:
        conditions.append(Transaction.posting_date >= date_from)
    if date_to:
        conditions.append(Transaction.posting_date <= date_to)
    if transaction_type:
        conditions.append(Transaction.transaction_type == transaction_type)
    if status_filter:
        conditions.append(Transaction.status == status_filter)
    if needs_review is not None:
        conditions.append(Transaction.needs_review.is_(needs_review))
    total = db.scalar(select(func.count(Transaction.id)).where(*conditions)) or 0
    if uncategorized_view and sort_by == "category":
        sort_by, sort_direction = "date", "desc"
    query = select(Transaction).options(*_transaction_options()).where(*conditions)
    if sort_by == "merchant":
        query = query.outerjoin(Transaction.merchant)
        column = func.lower(func.coalesce(func.nullif(Merchant.display_name, ""), Transaction.original_description))
    elif sort_by == "account":
        query = query.join(Transaction.account)
        column = func.lower(Account.name)
    elif sort_by == "category":
        query = query.outerjoin(Transaction.category)
        column = func.lower(func.coalesce(func.nullif(Category.name, ""), "Uncategorized"))
    else:
        column = {
            "amount": Transaction.amount,
            "status": Transaction.status,
        }.get(sort_by, Transaction.posting_date)
    order = column.asc() if sort_direction == "asc" else column.desc()
    tie_breakers = [Transaction.created_at.desc(), Transaction.id.asc()]
    if sort_by != "date":
        tie_breakers.insert(0, Transaction.posting_date.desc())
    items = db.scalars(
        query.order_by(order, *tie_breakers)
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()
    return {
        "items": [_transaction_out(item) for item in items],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/transactions/{transaction_id}")
def get_transaction(transaction_id: str, db: Db) -> dict[str, Any]:
    transaction = db.scalar(
        select(Transaction).options(*_transaction_options()).where(Transaction.id == transaction_id)
    )
    if transaction is None:
        raise HTTPException(404, "Transaction not found")
    result = _transaction_out(transaction)
    result["raw_metadata"] = transaction.raw_metadata
    result["reviews"] = [
        {
            "id": review.id,
            "reason": review.reason,
            "details": review.details,
            "status": review.status.value,
            "resolution": review.resolution,
        }
        for review in transaction.reviews
    ]
    return result


def _require_category(db: Session, category_id: str | None) -> Category | None:
    if category_id is None:
        return None
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(422, "Category not found")
    return category


def _remember_category_rule(db: Session, transaction: Transaction, category: Category) -> None:
    pattern = (
        transaction.merchant.display_name
        if transaction.merchant
        else transaction.ultimate_creditor or transaction.counterparty
    )
    if not pattern:
        return
    if is_multi_category_merchant(transaction.merchant):
        raise HTTPException(
            422,
            "This merchant sells across multiple categories. Save this transaction only instead.",
        )
    if transaction.merchant:
        transaction.merchant.default_category = category
    existing = db.scalar(
        select(CategoryRule).where(
            CategoryRule.category_id == category.id,
            CategoryRule.match_field == RuleMatchField.MERCHANT,
            func.lower(CategoryRule.pattern) == pattern.casefold(),
        )
    )
    if existing is None:
        db.add(
            CategoryRule(
                name=f"Remember {pattern[:120]}",
                match_field=RuleMatchField.MERCHANT,
                pattern=pattern[:500],
                category=category,
                priority=50,
            )
        )


def _apply_transaction_update(
    db: Session, transaction: Transaction, payload: TransactionUpdate
) -> None:
    fields = payload.model_fields_set
    if "category_id" in fields:
        transaction.category = _require_category(db, payload.category_id)
        if transaction.category:
            transaction.classification_confidence = Decimal("1.00")
            transaction.classification_source = "manual"
            transaction.classification_explanation = "Category selected manually."
            transaction.classification_evidence = {"manual": True}
            transaction.needs_review = False
            for review in transaction.reviews:
                if review.status == ReviewStatus.OPEN:
                    review.status = ReviewStatus.RESOLVED
                    review.resolution = "Resolved through manual categorization"
                    review.resolved_at = utcnow()
        else:
            transaction.classification_confidence = Decimal("0")
            transaction.classification_source = "unclassified"
            transaction.classification_explanation = "Category cleared manually."
            transaction.classification_evidence = {"manual": True}
    if payload.transaction_type is not None:
        transaction.transaction_type = payload.transaction_type
    if payload.tags is not None:
        transaction.tags = sorted({tag.strip() for tag in payload.tags if tag.strip()})[:50]
    if "user_note" in fields:
        transaction.user_note = payload.user_note.strip() if payload.user_note else None
    if payload.needs_review is not None:
        transaction.needs_review = payload.needs_review
        if not payload.needs_review:
            for review in transaction.reviews:
                if review.status == ReviewStatus.OPEN:
                    review.status = ReviewStatus.RESOLVED
                    review.resolution = "Resolved through transaction classification"
                    review.resolved_at = utcnow()
    if payload.remember_category:
        if transaction.category is None:
            raise HTTPException(422, "Select a category before remembering this preference")
        _remember_category_rule(db, transaction, transaction.category)


@router.post("/transactions/reclassify")
def reclassify_transactions(payload: ReclassifyRequest, db: Db) -> dict[str, int]:
    if get_settings().classification_mode == "local_ml":
        raise HTTPException(409, "Run local classification with python -m app.ml_cli run.")
    conditions = []
    if payload.only_needs_review:
        conditions.append(Transaction.needs_review.is_(True))
    if not payload.include_manual:
        conditions.append(
            or_(
                Transaction.classification_source.is_(None),
                Transaction.classification_source.not_in(
                    {"manual", "internal_transfer_match", "fully_refunded", "refund_match"}
                ),
            )
        )
    transactions = db.scalars(
        select(Transaction).options(*_transaction_options()).where(*conditions)
    ).all()
    updated = 0
    resolved = 0
    still_review = 0
    for transaction in transactions:
        if transaction.splits:
            continue
        transaction_type, classification = classify_transaction(db, transaction)
        transaction.transaction_type = transaction_type
        transaction.category = classification.category
        transaction.classification_confidence = classification.confidence
        transaction.classification_source = classification.source
        transaction.classification_explanation = classification.explanation
        transaction.classification_evidence = classification.evidence
        transaction.needs_review = classification.review_required
        open_reviews = [
            review for review in transaction.reviews if review.status == ReviewStatus.OPEN
        ]
        if classification.review_required:
            still_review += 1
            if not open_reviews:
                db.add(
                    TransactionReview(
                        transaction=transaction,
                        reason="ambiguous_classification",
                        details={
                            "classification_source": classification.source,
                            "confidence": format(classification.confidence, "f"),
                            "explanation": classification.explanation,
                        },
                    )
                )
        else:
            for review in open_reviews:
                review.status = ReviewStatus.RESOLVED
                review.resolution = "Resolved by classification engine"
                review.resolved_at = utcnow()
            resolved += 1
        updated += 1
    db.flush()
    return {"updated": updated, "resolved": resolved, "still_review": still_review}


class CategoryDecision(BaseModel):
    current: list[str]
    suggested: list[str]
    apply: bool


@router.post("/classification/review/{transaction_id}")
def decide_category(transaction_id: str, decision: CategoryDecision, db: Db):
    proposal = next((p for p in category_reviews(db) if p["id"] == transaction_id), None)
    if not proposal or proposal["current"] != decision.current or proposal["suggested"] != decision.suggested:
        raise HTTPException(409, "This classification changed. Refresh the list before applying.")
    tx = db.get(Transaction, transaction_id)
    path = ["Expenses", *proposal["suggested"]]
    if decision.apply:
        category = ensure_category_path(db, path)
        _apply_transaction_update(db, tx, TransactionUpdate(category_id=category.id))
    else:
        if tx.category_id and tx.classification_source == "merchant_profile":
            _apply_transaction_update(db, tx, TransactionUpdate(category_id=tx.category_id))
        tx.classification_evidence = {**(tx.classification_evidence or {}), "dismissed_path": path}
    db.flush()
    return {"updated": decision.apply}


@router.get("/classification/merchant-queue")
def merchant_classification_queue(db: Db, limit: int = Query(30, ge=1, le=100)) -> dict[str, Any]:
    transactions = db.scalars(
        select(Transaction)
        .options(selectinload(Transaction.merchant))
        .where(
            Transaction.is_finalized.is_(True),
            Transaction.transaction_type.not_in(
                {TransactionType.TRANSFER, TransactionType.ADJUSTMENT}
            ),
        )
    ).all()
    local_mode = get_settings().classification_mode == "local_ml"
    review_groups = spending_review_members(db) if local_mode else {}
    unresolved = set().union(*review_groups.values())
    if local_mode:
        transactions = [
            tx for tx in transactions
            if tx.amount < 0 and tx.transaction_type in {TransactionType.EXPENSE, TransactionType.FEE}
            and "fully_refunded" not in (tx.tags or [])
        ]
    queue: dict[str, dict[str, Any]] = {}
    classified = 0
    high_confidence = 0
    review = 0
    for transaction in transactions:
        if transaction.needs_review:
            review += 1
        covered = (
            transaction.id not in unresolved if local_mode
            else transaction.category is not None and transaction.category.name != "Uncategorized"
        )
        if covered:
            classified += 1
        if (
            transaction.classification_confidence is not None
            and transaction.classification_confidence >= Decimal("0.90")
            and not transaction.needs_review
            and covered
        ):
            high_confidence += 1
        if not transaction.needs_review or transaction.merchant is None:
            continue
        item = queue.setdefault(
            transaction.merchant.id,
            {
                "merchant_id": transaction.merchant.id,
                "merchant": transaction.merchant.display_name,
                "transaction_count": 0,
                "total_amount": Decimal("0"),
                "currency": transaction.currency,
                "latest_date": transaction.posting_date,
                "example": transaction.original_description,
                "multi_category": is_multi_category_merchant(transaction.merchant),
            },
        )
        item["transaction_count"] += 1
        item["total_amount"] += abs(_cash_effect(transaction))
        if transaction.posting_date > item["latest_date"]:
            item["latest_date"] = transaction.posting_date
            item["example"] = transaction.original_description

    ranked = sorted(
        queue.values(),
        key=lambda item: (item["total_amount"], item["transaction_count"]),
        reverse=True,
    )[:limit]
    return {
        "summary": {
            "total": len(transactions),
            "classified": classified,
            "high_confidence": high_confidence,
            "needs_review": review,
            "coverage_percent": round(classified / len(transactions) * 100, 1)
            if transactions
            else 100.0,
        },
        "items": [
            {
                **item,
                "total_amount": _money(item["total_amount"]),
                "latest_date": item["latest_date"].isoformat(),
            }
            for item in ranked
        ],
        "category_reviews": category_reviews(db) if local_mode else [],
        "review_groups": [
            {"reason": reason, "transaction_count": len(members)}
            for reason, members in sorted(review_groups.items(), key=lambda item: (-len(item[1]), item[0]))
        ],
    }


@router.post("/classification/merchants/{merchant_id}")
def assign_merchant_category(
    merchant_id: str, payload: MerchantCategoryAssignment, db: Db
) -> dict[str, Any]:
    merchant = db.get(Merchant, merchant_id)
    if merchant is None:
        raise HTTPException(404, "Merchant not found")
    if is_multi_category_merchant(merchant):
        raise HTTPException(
            422,
            "This merchant sells across multiple categories and must be reviewed "
            "transaction by transaction",
        )
    category = _require_category(db, payload.category_id)
    if category is None:
        raise HTTPException(422, "Category is required")
    merchant.default_category = category
    updated = 0
    if payload.apply_to_history:
        transactions = db.scalars(
            select(Transaction)
            .options(selectinload(Transaction.reviews), selectinload(Transaction.splits))
            .where(
                Transaction.merchant_id == merchant.id,
                Transaction.is_finalized.is_(True),
                Transaction.amount < 0,
                Transaction.transaction_type.in_({TransactionType.EXPENSE, TransactionType.FEE}),
                or_(
                    Transaction.classification_source.is_(None),
                    Transaction.classification_source.not_in({"manual", "user_rule"}),
                ),
            )
        ).all()
        for transaction in transactions:
            if (
                transaction.splits or "fully_refunded" in (transaction.tags or [])
                or (transaction.classification_evidence or {}).get("manual") is True
                or (category.name in {RENT, RENTAL_DEPOSIT} and
                    (purchase_path(transaction) or [None, None])[1] in {RENT, RENTAL_DEPOSIT} - {category.name})
            ):
                continue
            transaction.category = category
            transaction.classification_confidence = Decimal("1.00")
            transaction.classification_source = "merchant_profile"
            transaction.classification_explanation = (
                f"Used the saved category for {merchant.display_name}."
            )
            transaction.classification_evidence = {"merchant_id": merchant.id, "confirmed": True}
            transaction.needs_review = False
            for review_item in transaction.reviews:
                if review_item.status == ReviewStatus.OPEN:
                    review_item.status = ReviewStatus.RESOLVED
                    review_item.resolution = "Resolved through merchant profile"
                    review_item.resolved_at = utcnow()
            updated += 1
    db.flush()
    return {
        "merchant_id": merchant.id,
        "merchant": merchant.display_name,
        "category_id": category.id,
        "category": category.name,
        "updated": updated,
    }


@router.patch("/transactions/{transaction_id}")
def update_transaction(transaction_id: str, payload: TransactionUpdate, db: Db) -> dict[str, Any]:
    transaction = db.scalar(
        select(Transaction).options(*_transaction_options()).where(Transaction.id == transaction_id)
    )
    if transaction is None:
        raise HTTPException(404, "Transaction not found")
    _apply_transaction_update(db, transaction, payload)
    db.flush()
    return _transaction_out(transaction)


@router.post("/transactions/bulk")
def bulk_update_transactions(payload: BulkTransactionUpdate, db: Db) -> dict[str, int]:
    transactions = db.scalars(select(Transaction).where(Transaction.id.in_(set(payload.ids)))).all()
    if len(transactions) != len(set(payload.ids)):
        raise HTTPException(404, "One or more transactions were not found")
    update_payload = TransactionUpdate.model_validate(
        payload.model_dump(exclude={"ids"}, exclude_unset=True)
    )
    for transaction in transactions:
        _apply_transaction_update(db, transaction, update_payload)
    db.flush()
    return {"updated": len(transactions)}


@router.post("/transactions/{transaction_id}/splits")
def split_transaction(transaction_id: str, payload: SplitRequest, db: Db) -> dict[str, Any]:
    transaction = db.scalar(
        select(Transaction).options(*_transaction_options()).where(Transaction.id == transaction_id)
    )
    if transaction is None:
        raise HTTPException(404, "Transaction not found")
    categories: dict[str, Category] = {}
    for split in payload.splits:
        category = _require_category(db, split.category_id)
        assert category is not None
        categories[category.id] = category
    requested_total = sum((split.amount for split in payload.splits), Decimal("0"))
    sign = Decimal("-1") if transaction.amount < 0 and requested_total > 0 else Decimal("1")
    normalized_total = requested_total * sign
    if normalized_total != transaction.amount:
        raise HTTPException(
            422,
            f"Split amounts must total the transaction amount ({format(transaction.amount, 'f')})",
        )
    transaction.splits.clear()
    db.flush()
    for item in payload.splits:
        transaction.splits.append(
            TransactionSplit(
                category=categories[item.category_id],
                amount=item.amount * sign,
                memo=item.memo,
            )
        )
    db.flush()
    return _transaction_out(transaction)


@router.get("/reviews")
def list_reviews(
    db: Db,
    review_status: ReviewStatus = Query(ReviewStatus.OPEN, alias="status"),
) -> list[dict[str, Any]]:
    reviews = db.scalars(
        select(TransactionReview)
        .options(selectinload(TransactionReview.transaction).selectinload(Transaction.account))
        .where(TransactionReview.status == review_status)
        .order_by(TransactionReview.created_at.desc())
    ).all()
    return [
        {
            "id": review.id,
            "transaction_id": review.transaction_id,
            "reason": review.reason,
            "details": review.details,
            "status": review.status.value,
            "created_at": review.created_at.isoformat(),
            "transaction": {
                "description": review.transaction.original_description,
                "amount": _money(review.transaction.amount),
                "currency": review.transaction.currency,
                "posting_date": review.transaction.posting_date.isoformat(),
                "account_name": review.transaction.account.name,
            },
        }
        for review in reviews
    ]


@router.patch("/reviews/{review_id}")
def resolve_review(review_id: str, payload: ReviewResolution, db: Db) -> dict[str, Any]:
    review = db.get(TransactionReview, review_id)
    if review is None:
        raise HTTPException(404, "Review item not found")
    review.status = ReviewStatus.DISMISSED if payload.dismissed else ReviewStatus.RESOLVED
    review.resolution = payload.resolution
    review.resolved_at = datetime.now().astimezone()
    transaction = db.get(Transaction, review.transaction_id)
    if transaction is not None:
        remaining = db.scalar(
            select(func.count(TransactionReview.id)).where(
                TransactionReview.transaction_id == transaction.id,
                TransactionReview.status == ReviewStatus.OPEN,
                TransactionReview.id != review.id,
            )
        )
        transaction.needs_review = bool(remaining)
    db.flush()
    return {"id": review.id, "status": review.status.value}


def _account_out(db: Session, account: Account) -> dict[str, Any]:
    today = date.today()
    transaction_count = (
        db.scalar(select(func.count(Transaction.id)).where(Transaction.account_id == account.id))
        or 0
    )
    last_booked = db.scalar(select(func.max(Transaction.posting_date)).where(
        Transaction.account_id == account.id, Transaction.is_finalized.is_(True),
        Transaction.posting_date <= today,
    ))
    daily = statement_balances(db, account, today)
    balance, snapshot, latest = ledger_balance(db, account, today, today, daily)
    history = [
        {"date": day.isoformat(), "balance": _money(daily[day])}
        for day in sorted(daily)[-120:]
    ]
    return {
        "id": account.id,
        "name": account.name,
        "institution": account.institution.value,
        "external_id": account.external_id,
        "currency": account.currency,
        "balance": _money(balance),
        "current_balance": _money(account.current_balance),
        "balance_as_of": latest.isoformat() if latest else None,
        "balance_is_reconstructed": snapshot != latest,
        "last_reconciled_at": account.balance_as_of.isoformat() if account.balance_as_of else None,
        "last_booked_date": last_booked.isoformat() if last_booked else None,
        "is_owned": account.is_owned,
        "is_archived": account.is_archived,
        "transaction_count": transaction_count,
        "balance_history": history,
    }


@router.get("/accounts")
def list_accounts(db: Db, include_archived: bool = False) -> list[dict[str, Any]]:
    query = select(Account).order_by(Account.name)
    if not include_archived:
        query = query.where(Account.is_archived.is_(False))
    return [_account_out(db, account) for account in db.scalars(query).all()]


@router.post("/accounts", status_code=status.HTTP_201_CREATED)
def create_account(payload: AccountCreate, db: Db) -> dict[str, Any]:
    try:
        institution = Institution(payload.institution.casefold())
    except ValueError as exc:
        raise HTTPException(422, "Unsupported institution") from exc
    existing = db.scalar(
        select(Account).where(
            Account.institution == institution,
            Account.external_id == payload.external_id,
        )
    )
    if existing is not None:
        raise HTTPException(409, "Account already exists")
    account = Account(
        name=payload.name,
        institution=institution,
        external_id=payload.external_id,
        currency=payload.currency.upper(),
        current_balance=payload.current_balance,
        balance_as_of=payload.balance_as_of,
    )
    db.add(account)
    db.flush()
    return _account_out(db, account)


@router.get("/accounts/{account_id}")
def get_account(account_id: str, db: Db, month: str | None = None) -> dict[str, Any]:
    account = db.get(Account, account_id)
    if account is None:
        raise HTTPException(404, "Account not found")
    result = _account_out(db, account)
    start = _month_start(month)
    activity = db.scalars(
        select(Transaction).where(Transaction.account_id == account.id, Transaction.currency == account.currency,
            Transaction.is_finalized.is_(True), Transaction.posting_date >= start,
            Transaction.posting_date < min(_next_month(start), date.today() + timedelta(days=1)))
    ).all()
    result["monthly_activity"] = {
        "month": start.strftime("%Y-%m"),
        "count": len(activity),
        "money_in": _money(sum((max(Decimal(0), _cash_effect(t)) for t in activity), Decimal(0))),
        "money_out": _money(sum((max(Decimal(0), -_cash_effect(t)) for t in activity), Decimal(0))),
        "last_recorded": max((t.posting_date for t in activity), default=start).isoformat() if activity else None,
    }
    result["recent_transactions"] = [
        _transaction_out(transaction)
        for transaction in db.scalars(
            select(Transaction)
            .options(*_transaction_options())
            .where(Transaction.account_id == account.id)
            .order_by(Transaction.posting_date.desc())
            .limit(25)
        ).all()
    ]
    result["transfer_links"] = (
        db.scalar(
            select(func.count(TransferLink.id)).where(
                or_(
                    TransferLink.outgoing.has(Transaction.account_id == account.id),
                    TransferLink.incoming.has(Transaction.account_id == account.id),
                )
            )
        )
        or 0
    )
    return result


def _category_out(category: Category) -> dict[str, Any]:
    return {
        "id": category.id,
        "name": category.name,
        "parent_id": category.parent_id,
        "color": category.color,
        "icon": category.icon,
        "is_system": category.is_system,
        "is_income": category.is_income,
        "is_essential": category.is_essential,
        "sort_order": category.sort_order,
    }


@router.get("/categories")
def list_categories(db: Db) -> list[dict[str, Any]]:
    seed_categories(db)
    categories = db.scalars(select(Category).order_by(Category.sort_order, Category.name)).all()
    parents = {category.id: category.parent_id for category in categories}
    uncategorized_id = next(
        (category.id for category in categories if category.name == "Uncategorized"), None
    )
    allocations = (
        select(Transaction.id, Transaction.category_id)
        .where(~Transaction.splits.any())
        .union(select(TransactionSplit.transaction_id, TransactionSplit.category_id))
    )
    members: dict[str, set[str]] = defaultdict(set)
    spending: dict[str, Decimal] = defaultdict(Decimal)
    for transaction_id, category_id in db.execute(allocations):
        category_id = category_id or uncategorized_id
        seen = set()
        while category_id in parents and category_id not in seen:
            seen.add(category_id)
            members[category_id].add(transaction_id)
            category_id = parents[category_id]
    euro_transactions = db.scalars(
        select(Transaction)
        .options(
            selectinload(Transaction.category),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
        .where(Transaction.currency == "EUR", Transaction.is_finalized.is_(True))
    )
    for transaction in euro_transactions:
        for category, amount in _spending_parts(transaction):
            category_id = category.id if category else uncategorized_id
            seen = set()
            while category_id in parents and category_id not in seen:
                seen.add(category_id)
                spending[category_id] += amount
                category_id = parents[category_id]
    return [
        {
            **_category_out(category),
            "transaction_count": len(members[category.id]),
            "net_spending_eur": _money(spending[category.id]),
        }
        for category in categories
    ]


def _spending_tree_data(db: Session, categories: list[Category]):
    root = next((c for c in categories if c.name == "Expenses" and not c.parent_id), None)
    divisions = {
        c.id for c in categories if root and c.parent_id == root.id and c.name in EXPENSE_GROUPS
    }
    unknown = next(c.id for c in categories if c.name == "Uncategorized" and not c.parent_id)
    category_map = {c.id: c for c in categories}
    amounts: dict[str, Decimal] = defaultdict(Decimal)
    members: dict[str, set[str]] = defaultdict(set)
    unallocated_credits = Decimal(0)
    transactions = db.scalars(
        select(Transaction)
        .options(*_transaction_options())
        .where(
            Transaction.is_finalized.is_(True),
            Transaction.currency == "EUR",
            Transaction.posting_date <= date.today(),
        )
    )
    for transaction in transactions:
        for category, amount in _spending_parts(transaction):
            path = category_path(category, category_map)
            group = spending_category_group(transaction, amount, path)
            if group == "Unallocated credits":
                unallocated_credits -= amount
                continue
            rollup_ids = [item.id for item in path[1:]] if len(path) >= 2 and path[1].id in divisions else [unknown]
            for category_id in rollup_ids:
                amounts[category_id] += amount
                members[category_id].add(transaction.id)
    return amounts, members, unallocated_credits


@router.get("/categories/spending-tree")
def spending_tree(db: Db) -> dict[str, Any]:
    seed_categories(db)
    categories = db.scalars(select(Category).order_by(Category.sort_order, Category.name)).all()
    amounts, members, unallocated_credits = _spending_tree_data(db, categories)
    root = next((c for c in categories if c.name == "Expenses" and not c.parent_id), None)
    rows = []
    total = Decimal(0)
    for category in categories:
        top = root and category.parent_id == root.id and category.name in EXPENSE_GROUPS
        top = top or (category.name == "Uncategorized" and not category.parent_id)
        if not top and category.id not in members:
            continue
        if top:
            total += amounts[category.id]
        rows.append(
            {
                **_category_out(category),
                "parent_id": None if top else category.parent_id,
                "transaction_count": len(members[category.id]),
                "net_spending_eur": _money(amounts[category.id]),
            }
        )
    return {
        "categories": rows,
        "total": _money(total - unallocated_credits),
        "unallocated_credits": _money(unallocated_credits),
    }


def _category_family_ids(categories: list[Category], root_id: str) -> set[str]:
    children: dict[str, list[str]] = defaultdict(list)
    for category in categories:
        if category.parent_id:
            children[category.parent_id].append(category.id)
    result = {root_id}
    pending = [root_id]
    while pending:
        child_ids = children.get(pending.pop(), [])
        for child_id in child_ids:
            if child_id not in result:
                result.add(child_id)
                pending.append(child_id)
    return result


@router.get("/categories/{category_id}/insights")
def category_insights(
    category_id: str,
    db: Db,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(404, "Category not found")
    categories = db.scalars(select(Category)).all()
    family_ids = _category_family_ids(categories, category.id)
    tracked_types = (
        {TransactionType.INCOME}
        if category.is_income
        else {
            TransactionType.EXPENSE,
            TransactionType.FEE,
            TransactionType.REFUND,
            TransactionType.CASHBACK,
        }
    )
    conditions = [
        or_(
            Transaction.category_id.in_(family_ids),
            Transaction.splits.any(TransactionSplit.category_id.in_(family_ids)),
        ),
        Transaction.is_finalized.is_(True),
        Transaction.transaction_type.in_(tracked_types),
    ]
    all_conditions = [
        Transaction.is_finalized.is_(True),
        Transaction.transaction_type.in_(tracked_types),
    ]
    if date_from:
        conditions.append(Transaction.posting_date >= date_from)
        all_conditions.append(Transaction.posting_date >= date_from)
    if date_to:
        conditions.append(Transaction.posting_date <= date_to)
        all_conditions.append(Transaction.posting_date <= date_to)
    transactions = db.scalars(
        select(Transaction)
        .options(*_transaction_options())
        .where(*conditions)
        .order_by(Transaction.posting_date.desc(), Transaction.created_at.desc())
    ).all()
    all_transactions = db.scalars(select(Transaction).where(*all_conditions)).all()

    def spend_value(transaction: Transaction) -> Decimal:
        effect = _cash_effect(transaction)
        if category.is_income:
            return max(Decimal("0"), effect)
        if transaction.transaction_type in {TransactionType.REFUND, TransactionType.CASHBACK}:
            return -max(Decimal("0"), effect)
        return max(Decimal("0"), -effect)

    total = Decimal("0")
    all_spending = sum((spend_value(item) for item in all_transactions), Decimal("0"))
    months: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    merchants: dict[str, dict[str, Any]] = {}
    child_totals: dict[str, Decimal] = defaultdict(lambda: Decimal("0"))
    confidence_total = Decimal("0")
    confidence_count = 0
    category_map = {item.id: item for item in categories}
    for transaction in transactions:
        allocations = (
            [(transaction.category, spend_value(transaction))]
            if category.is_income
            else _spending_parts(transaction)
        )
        parts = [(item.id, value) for item, value in allocations if item and item.id in family_ids]
        amount = sum((value for _, value in parts), Decimal("0"))
        total += amount
        month = transaction.posting_date.strftime("%Y-%m")
        months[month] += amount
        merchant_name = (
            transaction.merchant.display_name
            if transaction.merchant
            else transaction.counterparty or transaction.original_description
        )
        merchant_key = transaction.merchant_id or merchant_name.casefold()
        merchants.setdefault(
            merchant_key,
            {"merchant": merchant_name, "amount": Decimal("0"), "count": 0},
        )
        merchants[merchant_key]["amount"] += amount
        merchants[merchant_key]["count"] += 1
        for child_id, part in parts:
            if not child_id or child_id not in family_ids or child_id == category.id:
                continue
            node = category_map.get(child_id)
            seen = set()
            while node and node.parent_id and node.parent_id != category.id and node.id not in seen:
                seen.add(node.id)
                node = category_map.get(node.parent_id)
            if node and node.parent_id == category.id:
                child_totals[node.id] += part
        if transaction.classification_confidence is not None:
            confidence_total += transaction.classification_confidence
            confidence_count += 1

    return {
        "category": _category_out(category),
        "included_category_ids": sorted(family_ids),
        "date_from": date_from.isoformat() if date_from else None,
        "date_to": date_to.isoformat() if date_to else None,
        "total_spent": _money(total),
        "share_of_spending": _money(total / all_spending * Decimal("100"))
        if all_spending
        else "0.0000",
        "transaction_count": len(transactions),
        "average_transaction": _money(total / len(transactions)) if transactions else "0.0000",
        "review_count": sum(item.needs_review for item in transactions),
        "average_confidence": _money(confidence_total / confidence_count)
        if confidence_count
        else None,
        "monthly": [
            {"month": month, "amount": _money(amount)} for month, amount in sorted(months.items())
        ],
        "merchants": [
            {
                "merchant": item["merchant"],
                "amount": _money(item["amount"]),
                "count": item["count"],
            }
            for item in sorted(merchants.values(), key=lambda value: value["amount"], reverse=True)
        ][:20],
        "subcategories": [
            {
                "category_id": child_id,
                "category": category_map[child_id].name,
                "color": category_map[child_id].color,
                "amount": _money(amount),
            }
            for child_id, amount in sorted(
                child_totals.items(), key=lambda item: item[1], reverse=True
            )
            if child_id in category_map
        ],
        "transactions": [_transaction_out(item) for item in transactions[:50]],
    }


def _category_name_exists(
    db: Session, name: str, parent_id: str | None, exclude_id: str | None = None
) -> bool:
    conditions = [func.lower(Category.name) == name.casefold()]
    conditions.append(
        Category.parent_id.is_(None) if parent_id is None else Category.parent_id == parent_id
    )
    if exclude_id:
        conditions.append(Category.id != exclude_id)
    return db.scalar(select(func.count(Category.id)).where(*conditions)) > 0


def _spending_label(name: str, parent: Category | None) -> str:
    while parent is not None:
        if parent.name in EXPENSE_GROUPS:
            return category_alias(name)
        parent = parent.parent
    return name


@router.post("/categories", status_code=status.HTTP_201_CREATED)
def create_category(payload: CategoryCreate, db: Db) -> dict[str, Any]:
    parent = _require_category(db, payload.parent_id)
    name = _spending_label(payload.name, parent)
    if _category_name_exists(db, name, payload.parent_id):
        raise HTTPException(409, "A category with this name already exists at this level")
    category = Category(
        name=name,
        parent=parent,
        color=payload.color,
        is_income=payload.is_income,
        is_essential=payload.is_essential,
    )
    db.add(category)
    db.flush()
    return _category_out(category)


@router.patch("/categories/{category_id}")
def update_category(category_id: str, payload: CategoryUpdate, db: Db) -> dict[str, Any]:
    category = db.get(Category, category_id)
    if category is None:
        raise HTTPException(404, "Category not found")
    values = payload.model_dump(exclude_unset=True)
    if category.is_system and category.name in EXPENSE_GROUPS:
        if (
            values.get("name", category.name) != category.name
            or values.get("parent_id", category.parent_id) != category.parent_id
        ):
            raise HTTPException(422, "Fixed spending groups cannot be renamed or moved")
    name = values.get("name", category.name)
    parent_id = values.get("parent_id", category.parent_id)
    if parent_id == category.id:
        raise HTTPException(422, "A category cannot be its own parent")
    if parent_id:
        parent = _require_category(db, parent_id)
        ancestor = parent
        while ancestor is not None:
            if ancestor.id == category.id:
                raise HTTPException(422, "Category hierarchy would contain a cycle")
            ancestor = ancestor.parent
        if "name" in values:
            name = values["name"] = _spending_label(name, parent)
    if _category_name_exists(db, name, parent_id, exclude_id=category.id):
        raise HTTPException(409, "A category with this name already exists at this level")
    for field, value in values.items():
        setattr(category, field, value)
    db.flush()
    return _category_out(category)


@router.post("/categories/{category_id}/merge")
def merge_category(category_id: str, payload: CategoryMerge, db: Db) -> dict[str, Any]:
    source = db.get(Category, category_id)
    target = db.get(Category, payload.target_category_id)
    if source is None or target is None:
        raise HTTPException(404, "Category not found")
    if source.is_system and source.name in EXPENSE_GROUPS:
        raise HTTPException(422, "Fixed spending groups cannot be merged")
    if source.id == target.id:
        raise HTTPException(422, "Choose a different target category")
    db.execute(
        update(Transaction)
        .where(Transaction.category_id == source.id)
        .values(category_id=target.id)
    )
    db.execute(
        update(TransactionSplit)
        .where(TransactionSplit.category_id == source.id)
        .values(category_id=target.id)
    )
    db.execute(
        update(CategoryRule)
        .where(CategoryRule.category_id == source.id)
        .values(category_id=target.id)
    )
    for settings in [*db.scalars(select(MonthlyPlan)), *db.scalars(select(MonthlyForecastDefaults))]:
        if source.id in (settings.living_category_ids or []):
            settings.living_category_ids = list(dict.fromkeys(
                target.id if key == source.id else key for key in settings.living_category_ids
            ))
    for budget in db.scalars(select(Budget).where(Budget.category_id == source.id)).all():
        target_budget = db.scalar(
            select(Budget).where(
                Budget.category_id == target.id,
                Budget.month == budget.month,
            )
        )
        if target_budget:
            target_budget.amount += budget.amount
            db.delete(budget)
        else:
            budget.category = target
    for child in list(source.children):
        child.parent = target
    db.delete(source)
    db.flush()
    return {"merged": category_id, "target_category_id": target.id}


def _rule_out(rule: CategoryRule) -> dict[str, Any]:
    return {
        "id": rule.id,
        "name": rule.name,
        "match_field": rule.match_field.value,
        "pattern": rule.pattern,
        "is_regex": rule.is_regex,
        "case_sensitive": rule.case_sensitive,
        "priority": rule.priority,
        "enabled": rule.enabled,
        "category_id": rule.category_id,
        "category_name": rule.category.name,
    }


@router.get("/category-rules")
def list_category_rules(db: Db) -> list[dict[str, Any]]:
    rules = db.scalars(
        select(CategoryRule)
        .options(selectinload(CategoryRule.category))
        .order_by(CategoryRule.priority, CategoryRule.name)
    ).all()
    return [_rule_out(rule) for rule in rules]


@router.post("/category-rules", status_code=status.HTTP_201_CREATED)
def create_category_rule(payload: CategoryRuleCreate, db: Db) -> dict[str, Any]:
    category = _require_category(db, payload.category_id)
    assert category is not None
    if payload.is_regex:
        try:
            re.compile(payload.pattern)
        except re.error as exc:
            raise HTTPException(422, f"Invalid regular expression: {exc}") from exc
    rule = CategoryRule(**payload.model_dump(exclude={"category_id"}), category=category)
    db.add(rule)
    db.flush()
    return _rule_out(rule)


@router.patch("/category-rules/{rule_id}")
def update_category_rule(rule_id: str, payload: CategoryRuleUpdate, db: Db) -> dict[str, Any]:
    rule = db.scalar(
        select(CategoryRule)
        .options(selectinload(CategoryRule.category))
        .where(CategoryRule.id == rule_id)
    )
    if rule is None:
        raise HTTPException(404, "Category rule not found")
    values = payload.model_dump(exclude_unset=True)
    if "category_id" in values:
        rule.category = _require_category(db, values.pop("category_id"))
    pattern = values.get("pattern", rule.pattern)
    is_regex = values.get("is_regex", rule.is_regex)
    if is_regex:
        try:
            re.compile(pattern)
        except re.error as exc:
            raise HTTPException(422, f"Invalid regular expression: {exc}") from exc
    for field, value in values.items():
        setattr(rule, field, value)
    db.flush()
    return _rule_out(rule)


@router.delete("/category-rules/{rule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_category_rule(rule_id: str, db: Db) -> None:
    rule = db.get(CategoryRule, rule_id)
    if rule is None:
        raise HTTPException(404, "Category rule not found")
    db.delete(rule)


def _spending_by_category(
    transactions: list[Transaction],
) -> dict[str, dict[str, Any]]:
    totals: dict[str, dict[str, Any]] = {}

    def add(category: Category | None, amount: Decimal) -> None:
        key = category.id if category else "uncategorized"
        if key not in totals:
            totals[key] = {
                "category_id": category.id if category else None,
                "category": category.name if category else "Uncategorized",
                "color": category.color if category else "#94a3b8",
                "amount": Decimal("0"),
            }
        totals[key]["amount"] += amount

    for transaction in transactions:
        for category, amount in _spending_parts(transaction):
            add(category, amount)
    return totals


def _analytics_range(date_from: date | None, date_to: date | None) -> tuple[date, date]:
    end_inclusive = date_to or date.today()
    start = date_from or (end_inclusive.replace(day=1) - timedelta(days=335)).replace(day=1)
    if start > end_inclusive:
        raise HTTPException(422, "date_from must be on or before date_to")
    return start, end_inclusive + timedelta(days=1)


def _recurring_candidates(transactions: list[Transaction]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], dict[str, Any]] = {}
    for transaction in transactions:
        if (
            transaction.transaction_type not in {TransactionType.EXPENSE, TransactionType.FEE}
            or transaction.amount >= 0
            or "fully_refunded" in (transaction.tags or [])
        ):
            continue
        raw_label = (
            transaction.merchant.display_name
            if transaction.merchant
            else transaction.ultimate_creditor
            or transaction.counterparty
            or transaction.original_description
        )
        text = f"{raw_label} {transaction.original_description}".casefold()
        if "miete" in text or re.search(r"\brent\b", text):
            key, label, kind, explicit = "semantic:rent", "Rent", "fixed_cost", True
        else:
            label = raw_label
            key = label.casefold()
            explicit = any(
                phrase in text
                for phrase in (
                    "subscription",
                    "membership",
                    "abonnement",
                    "chatgpt plus",
                    "spotify",
                    "netflix",
                    "amazon prime",
                )
            )
            kind = "subscription" if explicit else "installment" if "amazon" in key else "recurring"
        group = grouped.setdefault(
            (key, transaction.currency),
            {"label": label, "kind": kind, "explicit": explicit, "items": []},
        )
        group["explicit"] = group["explicit"] or explicit
        group["items"].append(transaction)

    candidates: list[dict[str, Any]] = []
    for group in grouped.values():
        items: list[Transaction] = group["items"]
        billing = monthly_billing_series(items) if group["kind"] in {"recurring", "subscription"} else []
        billed_items = [debit.transaction for debit in billing]
        billed_ids = {item.id for item in billed_items}
        items = [item for item in items if item.id not in billed_ids]
        clusters: list[list[Transaction]] = []
        if group["kind"] == "fixed_cost":
            clusters = [items]
        elif group["kind"] == "installment":
            by_amount: dict[Decimal, list[Transaction]] = defaultdict(list)
            for item in items:
                by_amount[abs(_cash_effect(item))].append(item)
            clusters = list(by_amount.values())
        else:
            for item in sorted(items, key=lambda value: abs(_cash_effect(value))):
                amount = abs(_cash_effect(item))
                matching_cluster = next(
                    (
                        cluster
                        for cluster in clusters
                        if abs(
                            amount
                            - sum((abs(_cash_effect(entry)) for entry in cluster), Decimal("0"))
                            / Decimal(len(cluster))
                        )
                        <= max(Decimal("0.50"), amount * Decimal("0.03"))
                    ),
                    None,
                )
                if matching_cluster is None:
                    clusters.append([item])
                else:
                    matching_cluster.append(item)

        if billing:
            clusters.append(billed_items)
        for cluster in clusters:
            cluster.sort(key=lambda item: item.posting_date)
            amounts = [abs(_cash_effect(item)) for item in cluster]
            average = sum(amounts, Decimal("0")) / Decimal(len(amounts))
            unique_dates = sorted({item.posting_date for item in cluster})
            intervals = [
                (right - left).days
                for left, right in zip(unique_dates, unique_dates[1:], strict=False)
            ]
            cadence: str | None = None
            cadence_days = 30
            confidence = Decimal("0")
            itemized = cluster is billed_items
            if itemized:
                cadence, cadence_days, confidence = "monthly", 30, Decimal("0.96")
            elif intervals:
                typical = int(round(median(intervals)))
                if (
                    group["kind"] != "fixed_cost"
                    and len(intervals) >= 2
                    and typical in {21, 28}
                    and all(gap == typical for gap in intervals)
                ):
                    cadence, cadence_days = f"every {typical} days", typical
                elif 20 <= typical <= 40 or (
                    group["kind"] == "fixed_cost" and 20 <= min(intervals) <= 40
                ):
                    cadence, cadence_days = "monthly", 30
                elif 75 <= typical <= 110:
                    cadence, cadence_days = "quarterly", 91
                elif 330 <= typical <= 400:
                    cadence, cadence_days = "yearly", 365
                if cadence:
                    deviations = [
                        min(
                            abs(interval - cadence_days * multiple)
                            for multiple in range(1, max(2, round(interval / cadence_days) + 2))
                        )
                        for interval in intervals
                    ]
                    regularity = max(
                        Decimal("0"),
                        Decimal("1")
                        - Decimal(sum(deviations))
                        / Decimal(max(1, len(deviations) * cadence_days)),
                    )
                    base = Decimal("0.70") if len(unique_dates) == 2 else Decimal("0.82")
                    confidence = min(Decimal("0.98"), base + regularity * Decimal("0.16"))
            elif group["explicit"] and not billing:
                cadence, cadence_days, confidence = "monthly", 30, Decimal("0.86")
            if cadence is None:
                continue

            last_item = cluster[-1]
            kind = "subscription" if itemized else group["kind"]
            use_latest = kind in {"fixed_cost", "installment"}
            expected_amount = billing[-1].amount if itemized else amounts[-1] if use_latest else average
            amount_basis = "monthly_billing_line" if itemized else "latest_payment" if use_latest else "average"
            label = group["label"]
            if kind == "installment":
                label = f"{label} · {_money(expected_amount)} {last_item.currency} recurring charge"
            next_date = last_item.posting_date + timedelta(days=cadence_days)
            calendar_monthly = cadence == "monthly"
            anchor_day = last_item.posting_date.day if calendar_monthly else None
            if itemized:
                anchor_day = 1
                next_date = shift_month(billing[-1].month, 1)
            elif calendar_monthly:
                following_month = shift_month(last_item.posting_date, 1)
                next_date = following_month.replace(
                    day=min(anchor_day, monthrange(following_month.year, following_month.month)[1])
                )
            identity = (
                f"{group['label']}:monthly_billing"
                if itemized else f"{group['label']}:{_money(average)}:{kind}"
            )
            if last_item.currency != "EUR":
                identity = f"{last_item.currency}:{identity}"
            candidates.append(
                {
                    "id": (
                        f"candidate:{hashlib.sha256(identity.casefold().encode()).hexdigest()[:16]}"
                    ),
                    "merchant_id": last_item.merchant_id,
                    "merchant_name": group["label"],
                    "display_name": label,
                    "amount": _money(expected_amount),
                    "expected_amount": _money(expected_amount),
                    "amount_basis": amount_basis,
                    "currency": last_item.currency,
                    "cadence": cadence,
                    "cadence_days": cadence_days,
                    "schedule": "calendar_monthly" if calendar_monthly else "days",
                    "anchor_day": anchor_day,
                    "end_mode": "open",
                    "end_date": None,
                    "remaining_installments": None,
                    "next_expected_date": next_date.isoformat(),
                    "last_payment_date": last_item.posting_date.isoformat(),
                    "status": "candidate",
                    "confirmed": False,
                    "confidence": float(confidence.quantize(Decimal("0.01"))),
                    "occurrences": len(cluster),
                    "kind": kind,
                    "category_name": last_item.category.name if last_item.category else None,
                    "source_transactions": [_transaction_out(item) for item in reversed(cluster)],
                }
            )
    return sorted(
        candidates,
        key=lambda candidate: Decimal(candidate["amount"] or "0"),
        reverse=True,
    )


@router.get("/analytics")
def analytics(
    db: Db,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict[str, Any]:
    start, end = _analytics_range(date_from, date_to)
    transactions = _finalized_between(db, start, end)
    monthly: list[dict[str, Any]] = []
    cursor = start.replace(day=1)
    while cursor < end:
        cursor_end = _next_month(cursor)
        income, expenses = _period_totals(
            [item for item in transactions if cursor <= item.posting_date < cursor_end]
        )
        net = income - expenses
        monthly.append(
            {
                "month": cursor.isoformat(),
                "income": _money(income),
                "expenses": _money(expenses),
                "net": _money(net),
                "savings_rate": (
                    float((net / income * Decimal("100")).quantize(Decimal("0.01")))
                    if income
                    else None
                ),
            }
        )
        cursor = cursor_end

    duration = end - start
    previous_start = start - duration
    previous = _finalized_between(db, previous_start, start)
    current_categories = _spending_by_category(transactions)
    previous_categories = _spending_by_category(previous)
    category_trends = []
    for key, current in current_categories.items():
        previous_amount = previous_categories.get(key, {}).get("amount", Decimal("0"))
        category_trends.append(
            {
                **{field: value for field, value in current.items() if field != "amount"},
                "amount": _money(max(Decimal("0"), current["amount"])),
                "previous_amount": _money(max(Decimal("0"), previous_amount)),
            }
        )
    category_trends.sort(key=lambda item: Decimal(item["amount"] or "0"), reverse=True)

    merchants: dict[str, dict[str, Any]] = {}
    fixed_total = Decimal("0")
    variable_total = Decimal("0")
    essential_total = Decimal("0")
    discretionary_total = Decimal("0")
    unclassified_total = Decimal("0")
    fixed_categories = {"housing", "subscriptions", "insurance", "administrative fees"}
    for transaction in transactions:
        if transaction.transaction_type not in {
            TransactionType.EXPENSE,
            TransactionType.FEE,
            TransactionType.REFUND,
            TransactionType.CASHBACK,
        }:
            continue
        amount = (
            -max(Decimal("0"), _cash_effect(transaction))
            if transaction.transaction_type in {TransactionType.REFUND, TransactionType.CASHBACK}
            else max(Decimal("0"), -_cash_effect(transaction))
        )
        label = (
            transaction.merchant.display_name
            if transaction.merchant
            else transaction.ultimate_creditor
            or transaction.counterparty
            or transaction.original_description
        )
        key = label.casefold()
        merchants.setdefault(key, {"merchant": label, "amount": Decimal("0"), "count": 0})
        merchants[key]["amount"] += amount
        merchants[key]["count"] += 1
        if transaction.category and transaction.category.name.casefold() in fixed_categories:
            fixed_total += amount
        else:
            variable_total += amount
        if transaction.category is None or transaction.category.is_essential is None:
            unclassified_total += amount
        elif transaction.category.is_essential:
            essential_total += amount
        else:
            discretionary_total += amount
    merchant_rows = [
        {"merchant": value["merchant"], "amount": _money(value["amount"]), "count": value["count"]}
        for value in sorted(merchants.values(), key=lambda value: value["amount"], reverse=True)[
            :25
        ]
        if value["amount"] > 0
    ]

    largest_changes = []
    for row in category_trends:
        current = Decimal(row["amount"] or "0")
        prior = Decimal(row["previous_amount"] or "0")
        change = current - prior
        percent = (change / prior * Decimal("100")) if prior else None
        largest_changes.append(
            {
                "label": row["category"],
                "current": row["amount"],
                "previous": row["previous_amount"],
                "change": _money(change),
                "change_percent": (
                    float(percent.quantize(Decimal("0.01"))) if percent is not None else None
                ),
            }
        )
    largest_changes.sort(key=lambda item: abs(Decimal(item["change"] or "0")), reverse=True)
    candidates = _recurring_candidates(transactions)
    return {
        "date_from": start.isoformat(),
        "date_to": (end - timedelta(days=1)).isoformat(),
        "monthly": monthly,
        "category_trends": category_trends,
        "merchants": merchant_rows,
        "fixed_vs_variable": {
            "fixed": _money(fixed_total),
            "variable": _money(variable_total),
        },
        "essential_vs_discretionary": {
            "essential": _money(essential_total),
            "discretionary": _money(discretionary_total),
            "unclassified": _money(unclassified_total),
        },
        "largest_changes": largest_changes[:10],
        "savings_rate": [
            {"month": row["month"], "rate": row["savings_rate"]}
            for row in monthly
            if row["savings_rate"] is not None
        ],
        "recurring_candidates": candidates,
    }


@router.get("/planning/opportunities")
def planning_opportunities(db: Db, months: int = Query(6, ge=2, le=12)) -> dict[str, Any]:
    today = date.today()
    current_month = today.replace(day=1)
    settings = month_report(db, current_month, today, spending_lookback_months=months)
    baseline = settings["assumptions"]["baseline_months"]
    if not baseline:
        return {"period": None, "opportunities": []}

    start = date.fromisoformat(f"{min(baseline)}-01")
    end = shift_month(date.fromisoformat(f"{max(baseline)}-01"), 1)
    candidates = _recurring_candidates(_finalized_between(db, start, end))
    recurring_debits = {
        row["id"] for candidate in candidates
        if candidate["kind"] in {"fixed_cost", "subscription", "installment"}
        for row in candidate["source_transactions"]
    }
    flexible = {DINING, LEISURE, CLOTHING}
    protected = {RENT, RENTAL_DEPOSIT, HEALTH, INSURANCE, EDUCATION, FINANCIAL_SERVICES}
    totals: dict[str, Decimal] = defaultdict(Decimal)
    purchases: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    credits: dict[tuple[str, str], Decimal] = defaultdict(Decimal)
    for month in baseline:
        report = month_report(db, date.fromisoformat(f"{month}-01"), today, private=True)
        for tx in report["transactions"]:
            original = tx["refund_of"] or tx["id"]
            if original in recurring_debits:
                continue
            for part in tx["allocations"]:
                root, *details = part["path"]
                if root in protected or root not in EXPENSE_GROUPS or part["bucket"] == "commitments":
                    continue
                priority = part["priority"]
                if priority == "essential" or (root not in flexible and priority != "reducible"):
                    continue
                amount = Decimal(part["net"])
                totals[root] += amount
                if amount < 0:
                    credits[root, original] += amount
                elif amount > 0:
                    row = purchases[root].setdefault(tx["id"], {
                        "id": tx["id"], "name": tx["merchant_name"] or tx["description"],
                        "date": tx["date"], "category": " › ".join(details), "amount": Decimal(0),
                    })
                    row["amount"] += amount

    opportunities = []
    for root, total in sorted(totals.items(), key=lambda row: row[1], reverse=True):
        if total <= 0:
            continue
        rows = []
        for purchase in purchases[root].values():
            net = purchase["amount"] + credits[root, purchase["id"]]
            if net > 0:
                rows.append({**purchase, "amount": _money(net)})
        rows.sort(key=lambda row: (Decimal(row["amount"]), row["date"]), reverse=True)
        opportunities.append({
            "name": root, "monthly_amount": _money(total / len(baseline)),
            "period_amount": _money(total), "purchases": rows,
        })
    return {
        "period": {"date_from": start.isoformat(), "date_to": (end - timedelta(days=1)).isoformat(),
                   "months": baseline, "coverage": settings["assumptions"]["baseline_source"]},
        "opportunities": opportunities,
    }


def _budget_spending(db: Session, month: date) -> dict[tuple[str, str], Decimal]:
    categories = {c.id: c for c in db.scalars(select(Category))}
    totals = defaultdict(Decimal)
    for transaction in db.scalars(
        select(Transaction).options(*_transaction_options()).where(
            Transaction.is_finalized.is_(True), Transaction.posting_date >= month,
            Transaction.posting_date < min(_next_month(month), date.today() + timedelta(days=1)),
        )
    ):
        for category, amount in _spending_parts(transaction):
            for ancestor in category_path(category, categories):
                totals[transaction.currency, ancestor.id] += amount
    return totals


def _budget_out(db: Session, budget: Budget, month: date | None = None, totals: dict | None = None) -> dict[str, Any]:
    month = month or budget.month
    totals = _budget_spending(db, month) if totals is None else totals
    spent = totals.get((budget.currency, budget.category_id), Decimal(0))
    return {
        "id": budget.id,
        "sync_version": _sync_version(budget),
        "category_id": budget.category_id,
        "category_name": budget.category.name,
        "month": month.isoformat(),
        "source_month": budget.month.isoformat(),
        "amount": _money(budget.amount),
        "spent": _money(spent),
        "remaining": _money(budget.amount - spent),
        "utilization_percent": (
            float((spent / budget.amount * Decimal("100")).quantize(Decimal("0.1")))
            if budget.amount
            else 0
        ),
        "currency": budget.currency,
        "rollover": budget.rollover,
        "repeat_monthly": budget.repeat_monthly,
    }


@router.get("/budgets")
def list_budgets(db: Db, month: str | None = None) -> list[dict[str, Any]]:
    start = _month_start(month)
    budgets = db.scalars(
        select(Budget)
        .options(selectinload(Budget.category))
        .where(or_(Budget.month == start, (Budget.month < start) & Budget.repeat_monthly.is_(True)))
        .order_by(Category.name, Budget.month.desc())
        .join(Budget.category)
    ).all()
    effective = {}
    for budget in budgets:
        effective.setdefault(budget.category_id, budget)
    totals = _budget_spending(db, start)
    return [_budget_out(db, budget, start, totals) for budget in effective.values()]


@router.get("/budget-limit")
def get_budget_limit(db: Db, month: str | None = None) -> dict[str, Any]:
    start = _month_start(month)
    limit = db.scalar(select(MonthlyBudgetLimit)
        .where(or_(MonthlyBudgetLimit.month == start,
                   (MonthlyBudgetLimit.month < start) & MonthlyBudgetLimit.repeat_monthly.is_(True)))
        .order_by(MonthlyBudgetLimit.month.desc()).limit(1))
    _, spent = _period_totals(_finalized_between(db, start, min(_next_month(start), date.today() + timedelta(days=1))))
    return {"month": start.isoformat(), "source_month": limit.month.isoformat() if limit else None,
            "amount": _money(limit.amount) if limit else None, "spent": _money(spent),
            "repeat_monthly": limit.repeat_monthly if limit else False}


@router.put("/budget-limit/{month}")
def save_budget_limit(month: str, payload: MonthlyBudgetLimitInput, db: Db) -> dict[str, Any]:
    start = _month_start(month)
    row = db.get(MonthlyBudgetLimit, start)
    if row is None:
        row = MonthlyBudgetLimit(month=start)
        db.add(row)
    row.amount = payload.amount
    row.repeat_monthly = payload.repeat_monthly
    db.flush()
    return get_budget_limit(db, month)


@router.delete("/budget-limit/{month}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget_limit(month: str, db: Db) -> None:
    row = db.get(MonthlyBudgetLimit, _month_start(month))
    if row is None:
        raise HTTPException(404, "Monthly limit not found")
    db.delete(row)


@router.post("/budgets", status_code=status.HTTP_201_CREATED)
def create_budget(payload: BudgetUpsert, db: Db) -> dict[str, Any]:
    category = _require_category(db, payload.category_id)
    assert category is not None
    budget = db.scalar(
        select(Budget).where(
            Budget.category_id == category.id,
            Budget.month == payload.month,
        )
    )
    if budget is None:
        budget = Budget(category=category, **payload.model_dump(exclude={"category_id"}))
        db.add(budget)
    else:
        budget.amount = payload.amount
        budget.currency = payload.currency.upper()
        budget.rollover = payload.rollover
        budget.repeat_monthly = payload.repeat_monthly
    db.flush()
    return _budget_out(db, budget)


@router.patch("/budgets/{budget_id}")
def update_budget(budget_id: str, payload: BudgetUpsert, db: Db) -> dict[str, Any]:
    budget = db.scalar(
        select(Budget).options(selectinload(Budget.category)).where(Budget.id == budget_id)
    )
    if budget is None:
        raise HTTPException(404, "Budget not found")
    category = _require_category(db, payload.category_id)
    assert category is not None
    conflict = db.scalar(
        select(Budget).where(
            Budget.category_id == category.id,
            Budget.month == payload.month,
            Budget.id != budget.id,
        )
    )
    if conflict:
        raise HTTPException(409, "A budget already exists for this category and month")
    budget.category = category
    budget.month = payload.month
    budget.amount = payload.amount
    budget.currency = payload.currency.upper()
    budget.rollover = payload.rollover
    budget.repeat_monthly = payload.repeat_monthly
    db.flush()
    return _budget_out(db, budget)


@router.delete("/budgets/{budget_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_budget(budget_id: str, db: Db) -> None:
    budget = db.get(Budget, budget_id)
    if budget is None:
        raise HTTPException(404, "Budget not found")
    db.delete(budget)


def _add_months(value: date, months: int) -> date:
    month_index = value.month - 1 + months
    year = value.year + month_index // 12
    month = month_index % 12 + 1
    return date(year, month, min(value.day, monthrange(year, month)[1]))


def _goal_out(goal: SavingsGoal) -> dict[str, Any]:
    remaining = max(Decimal("0"), goal.target_amount - goal.current_amount)
    today = date.today()
    months = None
    if remaining and goal.monthly_contribution:
        months = int((remaining / goal.monthly_contribution).to_integral_value(rounding=ROUND_CEILING))
    available_months = (
        (goal.target_date.year - today.year) * 12 + goal.target_date.month - today.month
        if goal.target_date and goal.target_date > today else 0
    )
    if available_months and _add_months(today, available_months) > goal.target_date:
        available_months -= 1
    needed = (remaining / available_months).quantize(Decimal("0.01"), rounding=ROUND_CEILING) if available_months else None
    return {
        "id": goal.id,
        "sync_version": _sync_version(goal),
        "name": goal.name,
        "target_amount": _money(goal.target_amount),
        "current_amount": _money(goal.current_amount),
        "remaining_amount": _money(remaining),
        "progress_percent": float(
            min(Decimal("100"), goal.current_amount / goal.target_amount * Decimal("100")).quantize(
                Decimal("0.1")
            )
        ),
        "currency": goal.currency,
        "target_date": goal.target_date.isoformat() if goal.target_date else None,
        "monthly_contribution": _money(goal.monthly_contribution),
        "required_monthly": _money(needed),
        "months_to_goal": months,
        "projected_completion_date": _add_months(today, months).isoformat() if months and months < (9999 - today.year) * 12 else None,
        "is_archived": goal.is_archived,
    }


@router.get("/savings-goals")
def list_savings_goals(db: Db, include_archived: bool = False) -> list[dict[str, Any]]:
    query = select(SavingsGoal).order_by(SavingsGoal.target_date, SavingsGoal.name)
    if not include_archived:
        query = query.where(SavingsGoal.is_archived.is_(False))
    return [_goal_out(goal) for goal in db.scalars(query).all()]


@router.post("/savings-goals", status_code=status.HTTP_201_CREATED)
def create_savings_goal(payload: SavingsGoalCreate, db: Db) -> dict[str, Any]:
    goal = SavingsGoal(**payload.model_dump())
    goal.currency = goal.currency.upper()
    db.add(goal)
    db.flush()
    return _goal_out(goal)


@router.patch("/savings-goals/{goal_id}")
def update_savings_goal(goal_id: str, payload: SavingsGoalUpdate, db: Db) -> dict[str, Any]:
    goal = db.get(SavingsGoal, goal_id)
    if goal is None:
        raise HTTPException(404, "Savings goal not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(goal, field, value)
    db.flush()
    return _goal_out(goal)


@router.delete("/savings-goals/{goal_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_savings_goal(goal_id: str, db: Db) -> None:
    goal = db.get(SavingsGoal, goal_id)
    if goal is None:
        raise HTTPException(404, "Savings goal not found")
    db.delete(goal)


def _recurring_out(payment: RecurringPayment) -> dict[str, Any]:
    settings = payment.metadata_json or {}
    end_mode, end_date, remaining = commitment_end(settings)
    cadence = (
        "monthly"
        if is_calendar_monthly(payment)
        else "quarterly"
        if 75 <= payment.cadence_days <= 110
        else "yearly"
        if 330 <= payment.cadence_days <= 400
        else f"every {payment.cadence_days} days"
    )
    return {
        "id": payment.id,
        "sync_version": _sync_version(payment),
        "merchant_id": payment.merchant_id,
        "merchant_name": payment.display_name,
        "display_name": payment.display_name,
        "amount": _money(payment.expected_amount),
        "expected_amount": _money(payment.expected_amount),
        "currency": payment.currency,
        "cadence": cadence,
        "cadence_days": payment.cadence_days,
        "next_expected_date": (
            payment.next_expected_date.isoformat() if payment.next_expected_date else None
        ),
        "status": "archived" if settings.get("archived") else "active" if payment.active else "inactive",
        "active": payment.active,
        "confirmed": payment.confirmed,
        "end_mode": end_mode,
        "end_date": end_date,
        "remaining_installments": remaining,
        "metadata": {**settings, "schedule": "calendar_monthly" if is_calendar_monthly(payment) else "days"},
        "kind": settings.get("kind"),
        "occurrences": settings.get("occurrences_paid"),
    }


def _linked_payment_transactions(payment: RecurringPayment) -> set[str]:
    return set(((payment.metadata_json or {}).get("matched_transactions") or {}).values())


def _existing_rent_accounts(db: Session, payments: list[RecurringPayment]) -> dict[str, set[str]]:
    rent_payments = {
        payment.id: _linked_payment_transactions(payment)
        for payment in payments
        if payment.confirmed and payment.active
        and ((payment.metadata_json or {}).get("kind") == "fixed_cost" or payment.display_name.casefold() == "rent")
    }
    accounts_by_transaction = dict(db.execute(
        select(Transaction.id, Transaction.account_id).join(Transaction.category).where(
            Transaction.id.in_({tx_id for ids in rent_payments.values() for tx_id in ids}),
            Category.name == RENT,
        )
    ).all())
    return {payment_id: {accounts_by_transaction[tx_id] for tx_id in ids if tx_id in accounts_by_transaction}
            for payment_id, ids in rent_payments.items()}


def _rent_candidate_already_scheduled(candidate: dict, payment: RecurringPayment, accounts: set[str]) -> bool:
    if not accounts or candidate["currency"] != payment.currency or Decimal(candidate["expected_amount"]) != payment.expected_amount:
        return False
    settings = payment.metadata_json or {}
    if not is_calendar_monthly(payment) or not payment.next_expected_date:
        return False
    anchor = settings.get("anchor_day") or payment.next_expected_date.day
    for row in candidate["source_transactions"]:
        if row["category_name"] != RENT or row["account_id"] not in accounts:
            continue
        booked = date.fromisoformat(row["posting_date"])
        scheduled = booked.replace(day=min(anchor, monthrange(booked.year, booked.month)[1]))
        if abs((scheduled - booked).days) <= 3:
            return True
    return False


@router.get("/recurring-payments")
def list_recurring_payments(db: Db, include_candidates: bool = True, include_archived: bool = False) -> list[dict[str, Any]]:
    stored = db.scalars(select(RecurringPayment).order_by(RecurringPayment.display_name)).all()
    results = [_recurring_out(payment) for payment in stored
               if include_archived or not (payment.metadata_json or {}).get("archived")]
    suggestions = cashback_suggestions(db, stored, _cash_effect)
    for row in results:
        if row["id"] in suggestions:
            row["cashback_suggestion"] = suggestions[row["id"]]
    if include_candidates:
        latest = db.scalar(
            select(func.max(Transaction.posting_date)).where(Transaction.is_finalized.is_(True))
        )
        candidates = (
            _recurring_candidates(
                _finalized_between(db, latest - timedelta(days=450), latest + timedelta(days=1))
            )
            if latest
            else []
        )
        stored_names = {payment.display_name.casefold() for payment in stored}
        handled_candidates = {
            (payment.metadata_json or {}).get("candidate_id")
            for payment in stored
            if (payment.metadata_json or {}).get("candidate_id")
        }
        linked_ids = {tx_id for payment in stored for tx_id in _linked_payment_transactions(payment)}
        rent_accounts = _existing_rent_accounts(db, stored)
        results.extend(
            candidate
            for candidate in candidates
            if candidate["display_name"].casefold() not in stored_names
            and candidate["id"] not in handled_candidates
            and not any(row["id"] in linked_ids for row in candidate["source_transactions"])
            and not any(_rent_candidate_already_scheduled(candidate, payment, rent_accounts.get(payment.id, set()))
                        for payment in stored)
        )
    return results


@router.get("/recurring-payments/forecast")
def recurring_payment_forecast(db: Db, months: int = Query(6, ge=1, le=12)) -> dict[str, Any]:
    today = date.today()
    current_month = today.replace(day=1)
    forecast = []
    for offset in range(months):
        month = shift_month(current_month, offset)
        report = month_report(db, month, today, include_commitment_names=True)
        amounts = report["forecast"]
        fixed = Decimal(report["actual"]["recurring"]) + Decimal(amounts["scheduled_expenses"]) - Decimal(amounts.get("remaining_cashback","0"))
        total = Decimal(amounts["expenses"]) if amounts["expenses"] is not None else None
        forecast.append({
            "month": report["month"],
            "amount": amounts["scheduled_expenses"],
            "cashbacks": amounts.get("cashbacks", []),
            "fixed": _money(fixed),
            "variable": _money(total - fixed) if total is not None else None,
            "living": _money(Decimal(report["actual"]["living"]) + Decimal(amounts["remaining_living"]))
            if amounts["remaining_living"] is not None else None,
            "other": amounts["remaining_other"],
            "planned_one_off": report["assumptions"]["planned_one_off"],
            "income": amounts["income"],
            "expenses": amounts["expenses"],
            "surplus": amounts["surplus"],
            "due": amounts["due"],
        })
    return {"currency": "EUR", "months": forecast}


@router.post("/recurring-payments", status_code=status.HTTP_201_CREATED)
def create_recurring_payment(payload: RecurringPaymentCreate, db: Db) -> dict[str, Any]:
    if payload.merchant_id and db.get(Merchant, payload.merchant_id) is None:
        raise HTTPException(422, "Merchant not found")
    if payload.confirmed and (candidate_id := payload.metadata.get("candidate_id")):
        incoming_links = set((payload.metadata.get("matched_transactions") or {}).values())
        if any((row.metadata_json or {}).get("candidate_id") == candidate_id
               or bool(incoming_links & _linked_payment_transactions(row))
               for row in db.scalars(select(RecurringPayment).where(RecurringPayment.confirmed.is_(True)))):
            raise HTTPException(409, "This payment is already recorded in Recurring Costs.")
    values = payload.model_dump(exclude={"metadata"})
    payment = RecurringPayment(**values, metadata_json=payload.metadata)
    payment.currency = payment.currency.upper()
    db.add(payment)
    db.flush()
    return _recurring_out(payment)


@router.patch("/recurring-payments/{payment_id}")
def update_recurring_payment(
    payment_id: str, payload: RecurringPaymentUpdate, db: Db
) -> dict[str, Any]:
    payment = db.get(RecurringPayment, payment_id)
    if payment is None:
        raise HTTPException(404, "Recurring payment not found")
    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(payment, field, value)
    if payload.active is True and (payment.metadata_json or {}).get("archived"):
        payment.metadata_json = {key: value for key, value in payment.metadata_json.items() if key != "archived"}
    db.flush()
    return _recurring_out(payment)


@router.post("/mobile/changes/{kind}/{identity}")
def apply_mobile_edit(kind: str, identity: str, payload: dict[str, Any], db: Db):
    from pydantic import ValidationError

    handlers = {
        "transactions": (Transaction, TransactionUpdate, update_transaction),
        "budgets": (Budget, BudgetUpsert, update_budget),
        "savings-goals": (SavingsGoal, SavingsGoalUpdate, update_savings_goal),
        "recurring-payments": (RecurringPayment, RecurringPaymentUpdate, update_recurring_payment),
    }
    if kind not in handlers:
        raise HTTPException(422, "Unsupported mobile edit")
    model, schema, update = handlers[kind]
    # Reserve the SQLite writer before reading, so the version check and edit are atomic.
    db.connection().exec_driver_sql("BEGIN IMMEDIATE")
    row = db.get(model, identity)
    if row is None or not payload.get("sync_version") or payload["sync_version"] != _sync_version(row):
        raise HTTPException(409, "Desktop version kept")
    try:
        changes = schema.model_validate(payload)
    except ValidationError as exc:
        raise HTTPException(422, "Invalid mobile edit") from exc
    if isinstance(changes, TransactionUpdate) and changes.remember_category:
        raise HTTPException(422, "Merchant rules require a live connection")
    return update(identity, changes, db)


@router.delete("/recurring-payments/{payment_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_recurring_payment(payment_id: str, db: Db) -> None:
    payment = db.get(RecurringPayment, payment_id)
    if payment is None:
        raise HTTPException(404, "Recurring payment not found")
    payment.active = False
    payment.metadata_json = {**(payment.metadata_json or {}), "archived": True}


@router.post("/imports/preview")
async def preview_imports(
    db: Db,
    files: Annotated[list[UploadFile], File(description="Financial statement exports")],
) -> dict[str, Any]:
    settings = get_settings()
    if not files:
        raise HTTPException(422, "Select at least one file")
    if len(files) > 20:
        raise HTTPException(422, "At most 20 files can be previewed together")
    parsed_files = []
    raw_files: list[tuple[str, bytes, str]] = []
    for upload in files:
        filename = Path(upload.filename or "upload").name
        content = await upload.read(settings.max_upload_bytes + 1)
        if not content:
            raise HTTPException(422, f"{filename} is empty")
        if len(content) > settings.max_upload_bytes:
            raise HTTPException(413, f"{filename} exceeds the upload size limit")
        sha256 = hashlib.sha256(content).hexdigest()
        try:
            parsed = parse_file(filename, content)
        except (ValueError, UnicodeError) as exc:
            raise HTTPException(422, f"{filename}: {exc}") from exc
        parsed_files.append((filename, sha256, parsed))
        raw_files.append((filename, content, sha256))
    preview = create_preview(db, parsed_files)
    if settings.preserve_raw_imports:
        batch_dir = settings.raw_import_directory.resolve() / preview["batch_id"]
        batch_dir.mkdir(parents=True, exist_ok=False)
        for filename, content, sha256 in raw_files:
            safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename).strip("._") or "upload"
            (batch_dir / f"{sha256[:12]}-{safe_name}").write_bytes(content)
    return preview


def _batch_out(batch: ImportBatch, include_payload: bool = False) -> dict[str, Any]:
    result = {
        "batch_id": batch.id,
        "id": batch.id,
        "status": batch.status.value,
        "filename": batch.filename,
        "file_sha256": batch.file_sha256,
        "summary": batch.summary,
        "warnings": batch.warnings,
        "created_at": batch.created_at.isoformat(),
        "confirmed_at": batch.confirmed_at.isoformat() if batch.confirmed_at else None,
    }
    if include_payload:
        result["items"] = batch.payload.get("transactions", [])[:500]
        result["items_truncated"] = len(batch.payload.get("transactions", [])) > 500
    return result


@router.get("/imports")
def list_imports(db: Db, limit: int = Query(50, ge=1, le=200)) -> list[dict[str, Any]]:
    batches = db.scalars(
        select(ImportBatch).order_by(ImportBatch.created_at.desc()).limit(limit)
    ).all()
    return [_batch_out(batch) for batch in batches]


@router.get("/imports/{batch_id}")
def get_import(batch_id: str, db: Db) -> dict[str, Any]:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "Import batch not found")
    return _batch_out(batch, include_payload=True)


@router.post("/imports/{batch_id}/confirm")
def confirm_import(batch_id: str, db: Db) -> dict[str, Any]:
    try:
        result = confirm_batch(db, batch_id)
        if result.get("imported"):
            after_import(db, batch_id)
        return result
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            409,
            "The import changed while it was being confirmed. Refresh and preview it again.",
        ) from exc


@router.delete("/imports/{batch_id}", status_code=status.HTTP_204_NO_CONTENT)
def discard_import(batch_id: str, db: Db) -> None:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise HTTPException(404, "Import batch not found")
    if batch.status != ImportStatus.PREVIEW:
        raise HTTPException(409, "Only unconfirmed previews can be discarded")
    settings = get_settings()
    if settings.preserve_raw_imports:
        root = settings.raw_import_directory.resolve()
        target = (root / batch.id).resolve()
        if target.parent == root and target.exists():
            shutil.rmtree(target)
    db.delete(batch)
