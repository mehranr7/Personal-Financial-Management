"""Local immutable checkpoints and separate retrospective model comparisons."""

import asyncio
import logging
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.dialects.sqlite import insert

from ..db import SessionLocal
from ..models import ForecastSnapshot, Transaction
from .monthly import month_report, shift_month

VERSION = "living-2"
FIELDS = ("income", "recurring", "living", "other_expenses", "expenses", "surplus")
BOOKED = (Transaction.currency == "EUR", Transaction.is_finalized.is_(True))


def prediction(report):
    f, a = report["forecast"], report["actual"]
    result = {k: f[k] for k in ("income", "expenses", "surplus")}
    result["recurring"] = str(
        Decimal(a["recurring"])
        + Decimal(f["scheduled_expenses"])
        - Decimal(f["remaining_cashback"])
    )
    result["living"] = (
        str(Decimal(a["living"]) + Decimal(f["remaining_living"]))
        if f["remaining_living"] is not None
        else None
    )
    result["other_expenses"] = str(
        Decimal(a["other_expenses"]) + Decimal(report["assumptions"]["planned_one_off"])
    )
    return result


def capture(db, today, batch=None):
    latest = db.scalar(
        select(func.max(Transaction.posting_date)).where(*BOOKED, Transaction.posting_date <= today)
    )
    if not latest:
        return
    start = today.replace(day=1)
    upcoming = shift_month(start, 1)
    checkpoints = [(start, "Import" if batch else f"Day {today.day}")]
    if today + timedelta(days=1) == upcoming:
        checkpoints.append((upcoming, "Before month · import" if batch else "Before month"))
    for month, reason in checkpoints:
        key = f"{month}:" + (f"import:{batch}" if batch else today.isoformat())
        if db.get(ForecastSnapshot, key):
            continue
        r = month_report(db, month, today, private=True)
        s = r["assumptions"]
        settings = {
            k: s[k]
            for k in (
                "living_category_ids",
                "income_lookback_months",
                "spending_lookback_months",
                "income_override",
                "living_override",
                "planned_one_off",
                "baseline_months",
                "income_baseline_months",
                "one_off_transaction_ids",
            )
        }
        detail = r["forecast"].get("living_detail", {})
        settings["range"] = [detail.get(k) for k in ("low", "high")]
        settings["spent"] = r["actual"]["living"]
        db.execute(
            insert(ForecastSnapshot)
            .values(
                key=key,
                month=month,
                reason=reason,
                version=VERSION,
                latest=latest,
                settings=settings,
                prediction=prediction(r),
            )
            .on_conflict_do_nothing(index_elements=["key"])
        )


def after_import(db, batch):
    db.flush()
    try:
        with db.begin_nested():
            capture(db, date.today(), batch)
    except Exception:
        logging.getLogger(__name__).warning("Could not save an import forecast checkpoint.")


def record_today():
    today = date.today()
    try:
        with SessionLocal.begin() as db:
            capture(db, today)
        return today
    except Exception:
        logging.getLogger(__name__).warning("Forecast checkpoint deferred.")
        return None


async def watch_dates(last):
    while True:
        await asyncio.sleep(60)
        if date.today() != last:
            last = await asyncio.to_thread(record_today)


def performance(db, month, today, day):
    audit = {"day": day, "scores": [], "folds": []}
    current = month_report(db, today.replace(day=1), today, private=True, performance=audit)
    audit["window"] = current["assumptions"]["spending_lookback_months"]
    end = shift_month(month, 1)
    first, last = db.execute(
        select(func.min(Transaction.posting_date), func.max(Transaction.posting_date)).where(
            *BOOKED,
            Transaction.posting_date >= month,
            Transaction.posting_date < end,
            Transaction.posting_date <= today,
        )
    ).one()
    covered = bool(first and first < month + timedelta(days=5) and last >= end - timedelta(days=5))
    snapshots = []
    actuals = {}
    for snap in db.scalars(
        select(ForecastSnapshot)
        .where(ForecastSnapshot.month == month)
        .order_by(ForecastSnapshot.captured_at.desc())
    ):
        settings = snap.settings
        window = settings["spending_lookback_months"]
        ids = settings["living_category_ids"]
        scope = (window, None if ids is None else tuple(ids))
        if scope not in actuals:
            report = month_report(
                db,
                month,
                today,
                spending_lookback_months=window,
                living_preview={"category_ids": ids, "override": None},
            )
            booked = dict(report["actual"], expenses=report["actual"]["net"])
            confirmed = report["assumptions"]["coverage_confirmed"]
            actuals[scope] = ({k: booked[k] for k in FIELDS}, confirmed)
        actual, confirmed = actuals[scope]
        status = (
            "Open"
            if end > today
            else "Confirmed"
            if confirmed
            else "Estimated coverage"
            if covered
            else "Incomplete"
        )
        errors = {
            k: str(Decimal(v) - Decimal(actual[k]))
            for k, v in snap.prediction.items()
            if v is not None and status in ("Confirmed", "Estimated coverage")
        }
        snapshots.append(
            dict(
                time=snap.captured_at.isoformat() + "Z",
                reason=snap.reason,
                latest=snap.latest,
                version=snap.version,
                prediction=snap.prediction,
                actual=actual,
                status=status,
                errors=errors,
                window=window,
                income_window=settings["income_lookback_months"],
                interval=settings["range"],
                spent=settings["spent"],
                manual=settings["living_override"] is not None,
            )
        )
    return {"snapshots": snapshots, "audit": audit, "last": last}
