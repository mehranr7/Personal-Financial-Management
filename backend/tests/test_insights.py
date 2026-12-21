from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.db import Base
from app.models import Account, Institution, MonthlyForecastDefaults
from app.services.insights import answer, covered, eur, insights, parts, validated
from app.taxonomy import DINING


def test_forecast_scenario_and_missing_history():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    today = date(2026, 12, 1)
    with Session(engine) as db:
        empty = insights(db, today, today)
        assert not empty["history"] and empty["balance"] is None
        assert empty["projected"] is None
        db.add_all(
            [
                MonthlyForecastDefaults(
                    id=1, income_override=Decimal(500), living_override=Decimal(200)
                ),
                Account(
                    name="Test",
                    external_id="test",
                    institution=Institution.MANUAL,
                    current_balance=Decimal(100),
                    balance_as_of=today,
                ),
            ]
        )
        db.flush()
        report = insights(db, today, today)
        assert report["balance"] == "400.0000"
        assert report["outlook"][1]["balance"] == "700.0000"
        assert "2027-01" in answer(report, "Can I buy a €600 guitar?", False)["comment"]
        assert "100,00 €" in answer(report, "اگر حقوقم ۲۰۰ یورو کم بشه", False)["comment"]
        assert report["projected"] == "300.0000"
        assert not any(c["id"] == "risk" for c in report["cards"])


def test_no_fixed_costs_or_essentials_in_suggestions():
    def row(value, bucket="living", priority="unspecified", name="Cafe"):
        return dict(
            merchant_name=name,
            description="Purchase",
            allocations=[dict(bucket=bucket, priority=priority, path=[DINING], net=value)],
        )

    rows = [
        row("10"),
        row("-2"),
        row("25", "commitments"),
        row("3", priority="essential"),
        row("9", name="Amazon"),
    ]
    assert parts(rows, True)[0][DINING] == 8
    assert parts(rows)[0][DINING] == 45


def test_coverage_and_model_guardrails():
    report = {
        "month": "2026-02",
        "forecast": {"closed_month": True},
        "assumptions": {"coverage_confirmed": False},
        "transactions": [{"date": "2026-02-02"}],
    }
    assert not covered(report)
    report["transactions"].append({"date": "2026-02-27"})
    assert covered(report)
    assert eur("105.0050") == "105,01 €"
    assert not validated('{"ids":["fake"],"comment":"Check."}', {"living": "ok"})
    assert not validated('{"ids":["living"],"comment":"Spend ۴۰۰."}', {"living": "ok"})
    assert validated('{"ids":["living"],"comment":"Check."}', {"living": "ok"})["model"]


def test_api_validation(client):
    assert client.get("/api/insights?month=9999-12").status_code == 422
    assert (
        client.post("/api/insights/ask", json={"month": "2026-01", "question": ""}).status_code
        == 422
    )
    assert client.get("/api/insights").status_code == 200
    assert (
        client.post(
            "/api/insights/ask", json={"month": "2025-01", "question": "summary"}
        ).status_code
        == 200
    )


def test_savings_answers_never_suggest_a_fixed_bill():
    report = {"cards": [{"id": "fixed", "title": "Rent", "text": "Rent"}]}
    assert not answer(report, "What could I cut to save more?", False)["ids"]
    report["cards"].append({"id": "save0", "title": "Dining", "text": "Dining"})
    assert answer(report, "What could I cut to save more?", False)["ids"] == ["save0"]


def test_comparison_counts_receipts_and_compares_equal_days():
    from app.services.insights import purchase_comparison

    def receipt(day, amount):
        return dict(
            date=f"2026-01-{day}",
            merchant_name="Cafe",
            allocations=[dict(bucket="living", path=[DINING], net=amount)],
        )

    history = [
        dict(transactions=[receipt("02", "5"), receipt("03", "5"), receipt("18", "30")])
        for _ in range(3)
    ]
    result = purchase_comparison(DINING, [receipt("04", "12")], history, 16)
    title, text, rows, delta = result
    assert "fewer" in title and "larger" in title and "20%" in text
    assert len(rows) == 7 and delta == 2
    assert purchase_comparison(DINING, [receipt("04", "12")], history[:1], 16) is None


def test_installments_compare_total_bills_and_account_for_replacements():
    from app.services.insights import installment_changes

    found = []

    def add(key, title, text, method, **kwargs):
        found.append((title, text, kwargs["impact"]))

    outlook = [dict(month="2027-01", fixed="150"), dict(month="2027-02", fixed="135")]
    payments = {"2027-01": {"old": Decimal("50")}, "2027-02": {"new": Decimal("30")}}
    installment_changes(outlook, payments, add)
    assert len(found) == 1 and found[0][2] == 15
    assert "20,00" in found[0][1] and "5,00" in found[0][1]
    payments["2027-02"]["new"] = Decimal("50")
    installment_changes(outlook, payments, add)
    assert len(found) == 1
