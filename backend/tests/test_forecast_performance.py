from collections import defaultdict
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base
from app.models import (
    Account,
    Category,
    ForecastSnapshot,
    Institution,
    MonthlyForecastDefaults,
    MonthlyPlan,
    Transaction,
    TransactionStatus,
    TransactionType,
)
from app.services.forecast_performance import capture, performance, prediction
from app.services.living_forecast import forecast_living, metrics


def test_checkpoint_immutable_no_backfill_and_closed_scoring():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        category = Category(name="Supplies", parent=Category(name="Expenses"))
        account = Account(name="Test", institution=Institution.SPARKASSE, external_id="example")
        db.add_all([category, account])
        db.flush()
        target = date(2024, 4, 1)
        capture(db, target)
        assert not db.scalars(select(ForecastSnapshot)).all()
        defaults = MonthlyForecastDefaults(
            id=1, living_category_ids=[category.id], spending_lookback_months=2
        )
        db.add(defaults)
        for month, cost in [(2, 20), (3, 40), (4, 45)]:
            db.add(MonthlyPlan(month=date(2024, month, 1), coverage_confirmed=True))
            db.add(
                Transaction(
                    account=account,
                    category=category,
                    import_batch_id="a",
                    source_uid=str(month),
                    source_hash=str(month),
                    amount=Decimal(-cost),
                    posting_date=date(2024, month, 12),
                    original_description="Market",
                    status=TransactionStatus.BOOKED,
                    is_finalized=True,
                    transaction_type=TransactionType.EXPENSE,
                )
            )
        db.flush()
        capture(db, date(2024, 3, 31))
        capture(db, target)
        defaults.living_category_ids = []
        db.flush()
        capture(db, target)
        capture(db, target, "batch")
        capture(db, target, "batch")
        live = performance(db, target, target, 0)["snapshots"]
        assert len(live) == 3 and not any(s["errors"] for s in live)
        closed = performance(db, target, date(2024, 5, 1), 0)["snapshots"]
        row = next(s for s in closed if s["reason"] == "Day 1")
        assert Decimal(row["prediction"]["living"]) == 30
        assert Decimal(row["actual"]["living"]) == 45
        assert Decimal(row["errors"]["living"]) == -15
        assert row["latest"] == date(2024, 3, 12)
        plan = db.scalar(select(MonthlyPlan).where(MonthlyPlan.month == target))
        plan.coverage_confirmed = False
        db.flush()
        assert not performance(db, target, date(2024, 5, 1), 0)["snapshots"][0]["errors"]


def test_net_components_balance_and_missing_forecasts():
    report = dict(
        actual=dict(recurring="50", living="10", other_expenses="3"),
        assumptions=dict(planned_one_off="5"),
        forecast=dict(
            income="100",
            expenses="96",
            surplus="4",
            scheduled_expenses="20",
            remaining_cashback="4",
            remaining_living="12",
        ),
    )
    result = prediction(report)
    assert sum(Decimal(result[k]) for k in ("recurring", "living", "other_expenses")) == 96
    report["forecast"].update(remaining_living=None, expenses=None, surplus=None)
    assert prediction(report)["living"] is None


def test_errors_and_holdout_isolation():
    assert metrics([(2, 0), (4, 4)]) == dict(n=2, mae=1, bias=1, rmse=1.41, wape=50)
    assert metrics([(2, 0)])["wape"] is None
    months = [date(2024, m, 1) for m in range(1, 10)]
    target = date(2024, 10, 1)
    series = defaultdict(dict, {m: {2: 5, 23: 8} for m in months})
    key = ("Supplies",)

    def simulate():
        audit = {}
        forecast_living(
            target,
            target.replace(day=21),
            months[-3:][::-1],
            months,
            3,
            {key: series},
            {key},
            audit,
        )
        return audit

    before = simulate()
    series[target][22] = 900
    assert simulate() == before
    series[months[-1]][22] = 999
    after = simulate()
    assert before["folds"][-1]["predicted"] == after["folds"][-1]["predicted"]
    assert before["folds"][-1]["actual"] != after["folds"][-1]["actual"]
    assert {s["n"] for s in before["scores"]} == {6}
    assert float(before["detail"]["low"]) <= before["estimate"] <= float(before["detail"]["high"])
