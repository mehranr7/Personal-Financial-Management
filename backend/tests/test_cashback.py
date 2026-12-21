from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import (
    MonthlyForecastDefaults,
    RecurringPayment,
    Transaction,
    TransactionStatus,
    TransactionType,
)
from app.schemas import CashbackRule
from app.services.monthly import month_report, cash_effect
from app.services.cashback import cashback_suggestions


@pytest.fixture()
def scenario():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        plan = RecurringPayment(
            display_name="Service",
            merchant_id="shop",
            active=True,
            confirmed=True,
            expected_amount=Decimal("40"),
            cadence_days=30,
            next_expected_date=date(2026, 12, 6),
            metadata_json={
                "schedule": "calendar_monthly",
                "kind": "subscription",
                "cashback": {"percent": "50", "delay_days": 3},
            },
        )
        db.add_all(
            [
                plan,
                MonthlyForecastDefaults(
                    id=1, income_override=Decimal(100), living_override=Decimal(0)
                ),
            ]
        )
        db.flush()
        yield db, plan


def book(db, key, day, value, account="wallet"):
    db.add(
        Transaction(
            id=key,
            account_id=account,
            import_batch_id="batch",
            source_uid=key,
            source_hash=key,
            posting_date=day,
            merchant_id="shop" if value < 0 else "bonus",
            amount=Decimal(str(value)),
            status=TransactionStatus.BOOKED,
            transaction_type=TransactionType.EXPENSE if value < 0 else TransactionType.CASHBACK,
            is_finalized=True,
            original_description="Service",
        )
    )
    db.flush()


def report(db, day):
    return month_report(db, day.replace(day=1), day, private=True)


def test_lifecycle(scenario):
    db, p = scenario
    before = report(db, date(2026, 12, 5))["forecast"]
    assert before["scheduled_expenses"] == "40.0000"
    assert before["remaining_expenses"] == "20.0000"
    book(db, "bill", date(2026, 12, 6), -40)
    paid = report(db, date(2026, 12, 6))["forecast"]
    assert paid["remaining_expenses"] == "-20.0000"
    assert paid["expenses"] == "20.0000"
    missing = report(db, date(2026, 12, 10))["forecast"]
    assert missing["cashbacks"][0]["status"] == "missing"
    assert missing["expenses"] == "40.0000"
    book(db, "credit", date(2026, 12, 9), 20.0)
    done = report(db, date(2026, 12, 10))
    assert done["actual"]["net"] == done["actual"]["recurring"] == "20.0000"
    assert done["forecast"]["remaining_expenses"] == "0.0000"
    assert done["forecast"]["surplus"] == before["surplus"]
    assert done["forecast"]["cashbacks"][0]["transaction_id"] == "credit"
    assert "cashbacks" not in month_report(db, date(2026, 12, 1), date(2026, 12, 10))["forecast"]


def test_cross_month_and_expiry(scenario):
    db, p = scenario
    p.next_expected_date = date(2026, 12, 30)
    p.metadata_json = {
        "schedule": "calendar_monthly",
        "cashback": {"percent": "50", "delay_days": 3, "end_date": "2026-12-30"},
    }
    book(db, "bill", date(2026, 12, 30), -40)
    assert report(db, date(2026, 12, 31))["forecast"]["expenses"] == "40.0000"
    jan = report(db, date(2027, 1, 1))["forecast"]
    assert jan["cashbacks"][0]["date"] == "2027-01-02"
    assert jan["expenses"] == "20.0000"
    book(db, "credit", date(2027, 1, 2), 20.0)
    assert report(db, date(2027, 1, 3))["forecast"]["expenses"] == "20.0000"
    assert not report(db, date(2027, 2, 1))["forecast"]["cashbacks"]


def test_collision_and_account(scenario):
    db, p = scenario
    book(db, "bill", date(2026, 12, 6), -40)
    book(db, "other", date(2026, 12, 9), 20.0, "different")
    assert report(db, date(2026, 12, 10))["forecast"]["cashbacks"][0]["status"] == "missing"
    for key in ["one", "two"]:
        book(db, key, date(2026, 12, 9), 20.0)
    assert report(db, date(2026, 12, 9))["forecast"]["cashbacks"][0]["status"] == "ambiguous"


def test_repeated_credit_suggestion(scenario):
    db, p = scenario
    for i in [10, 11]:
        book(db, str(i), date(2026, i, 6), -40)
        book(db, "c" + str(i), date(2026, i, 9), 20.0)
    p.metadata_json = {"matched_transactions": {"2026-10-06": "10", "2026-11-06": "11"}}
    rule = cashback_suggestions(db, [p], cash_effect)[p.id]
    assert rule["percent"] == "50.00" and rule["delay_days"] == 3
    with pytest.raises(ValueError):
        CashbackRule(percent=101, delay_days=3)
