from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api import _recurring_candidates, _recurring_out, recurring_payment_forecast, save_commitment_schedule
from app.db import Base
from app.models import (
    Account,
    Category,
    Institution,
    MonthlyForecastDefaults,
    MonthlyPlan,
    RecurringPayment,
    Transaction,
    TransactionSplit,
    TransactionStatus,
    TransactionType,
)
from app.services.monthly import forecast_dates, month_report, monthly_balance_summary, spending_parts
from app.services.reconciliation import reconcile_refunds
from app.schemas import CommitmentScheduleInput
from app.taxonomy import GROCERIES, LEISURE, RENT, RENTAL_DEPOSIT


def test_recurring_forecast_shows_full_month_fixed_variable_and_unavailable_totals(monkeypatch):
    reports = iter([
        {
            "month": "2026-12", "actual": {"recurring": "125", "living": "60"},
            "forecast": {"scheduled_expenses": "75", "remaining_living": "40", "remaining_other": "20",
                         "expenses": "335", "income": "500", "surplus": "165", "due": []},
            "assumptions": {"planned_one_off": "15"},
        },
        {
            "month": "2027-01", "actual": {"recurring": "0", "living": "0"},
            "forecast": {"scheduled_expenses": "150", "remaining_living": None, "remaining_other": "0",
                         "expenses": None, "income": "500", "surplus": None, "due": []},
            "assumptions": {"planned_one_off": "0"},
        },
    ])
    def report_with_names(db, month, today, *, include_commitment_names):
        assert include_commitment_names
        return next(reports)

    monkeypatch.setattr("app.api.month_report", report_with_names)
    with Session(create_engine("sqlite://")) as db:
        current, future = recurring_payment_forecast(db, months=2)["months"]
    assert (current["fixed"], current["variable"], current["expenses"]) == ("200.0000", "135.0000", "335")
    assert current["amount"] == "75"
    assert future["fixed"] == "150.0000"
    assert future["variable"] is None and future["expenses"] is None


def test_future_month_uses_regular_living_categories_and_excludes_one_offs():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        root = Category(name="Expenses")
        parent = Category(name=GROCERIES, parent=root)
        groceries = Category(name="Supermarkets", parent=parent)
        recreation = Category(name=LEISURE, parent=root)
        db.add_all([groceries, recreation])
        db.flush()
        db.add(MonthlyForecastDefaults(id=1, living_category_ids=[parent.id]))
        db.add(MonthlyPlan(month=date(2026, 11, 1), living_category_ids=[recreation.id]))
        db.add(MonthlyPlan(month=date(2026, 12, 1), planned_one_off=Decimal("10")))
        db.add(RecurringPayment(
            display_name="Rent",
            expected_amount=Decimal("400"),
            next_expected_date=date(2026, 12, 3),
            cadence_days=30,
            active=True,
            confirmed=True,
        ))
        for day, amount, kind, category in (
            (date(2026, 10, 1), "1500", TransactionType.INCOME, None),
            (date(2026, 9, 10), "-80", TransactionType.EXPENSE, groceries),
            (date(2026, 10, 9), "-100", TransactionType.EXPENSE, groceries),
            (date(2026, 10, 10), "-200", TransactionType.EXPENSE, groceries),
            (date(2026, 10, 11), "-50", TransactionType.EXPENSE, groceries),
            (date(2026, 10, 31), "-100", TransactionType.EXPENSE, recreation),
            (date(2026, 11, 3), "100", TransactionType.INCOME, None),
        ):
            db.add(Transaction(
                account_id="account",
                id=f"forecast-{day}",
                import_batch_id="batch",
                source_uid=f"forecast-{day}",
                source_hash="hash",
                posting_date=day,
                original_description="AMZN Mktp" if day.day == 11 else "Forecast fixture",
                amount=Decimal(amount),
                status=TransactionStatus.BOOKED,
                is_finalized=True,
                transaction_type=kind,
                category=category,
            ))
        db.add(MonthlyPlan(month=date(2026, 10, 1), one_off_transaction_ids=["forecast-2026-10-10"]))
        db.flush()
        report = month_report(db, date(2026, 12, 1), date(2026, 11, 30), private=True)
        assert report["assumptions"]["inherit_living_categories"] is True
        assert report["assumptions"]["baseline_source"] == "provisional"
        assert report["assumptions"]["baseline_months"] == ["2026-10"]
        assert report["forecast"]["remaining_living"] is None
        assert report["forecast"]["remaining_other"] == "0.0000"
        assert report["forecast"]["expenses"] is None
        assert report["forecast"]["due"][0]["name"] == "Rent"
        anonymized = month_report(db, date(2026, 12, 1), date(2026, 11, 30))
        assert anonymized["forecast"]["due"][0]["name"] == "Commitment 1"
        named = month_report(db, date(2026, 12, 1), date(2026, 11, 30), include_commitment_names=True)
        assert named["forecast"]["due"][0]["name"] == "Rent"
        assert "transactions" not in named
        assert all(not row["living"] for row in report["forecast"]["baseline_categories"])
        assert report["assumptions"]["living_category_paths"] == [[GROCERIES]]
        assert report["assumptions"]["living_baseline_allocations"] == []
        assert "baseline_categories" not in month_report(db, date(2026, 12, 1), date(2026, 11, 30))["forecast"]

        december = db.get(MonthlyPlan, date(2026, 12, 1))
        december.living_categories_set = True
        report = month_report(db, december.month, date(2026, 11, 30), private=True)
        assert report["assumptions"]["inherit_living_categories"] is False
        assert report["forecast"]["remaining_living"] is None
        assert report["forecast"]["remaining_other"] == "0.0000"
        assert report["forecast"]["expenses"] is None

        december.living_categories_set = False
        defaults = db.get(MonthlyForecastDefaults, 1)
        defaults.income_lookback_months = 1
        defaults.spending_lookback_months = 2
        db.get(MonthlyPlan, date(2026, 10, 1)).coverage_confirmed = True
        db.add(MonthlyPlan(month=date(2026, 9, 1), coverage_confirmed=True))
        db.flush()
        report = month_report(db, december.month, date(2026, 11, 30))
        assert report["assumptions"]["income_baseline_months"] == ["2026-10"]
        assert report["assumptions"]["baseline_months"] == ["2026-10", "2026-09"]
        assert report["forecast"]["income"] == "1500.0000"
        assert report["forecast"]["remaining_living"] == "90.0000"
        assert report["forecast"]["remaining_other"] == "0.0000"
        assert report["forecast"]["expenses"] == "500.0000"
        assert report["forecast"]["surplus"] == "1000.0000"
        preview = month_report(
            db, december.month, date(2026, 11, 30), private=True, spending_lookback_months=3,
        )
        assert preview["assumptions"]["baseline_months"] == ["2026-10", "2026-09"]
        assert preview["assumptions"]["forecast_defaults"]["living_category_ids"] == [parent.id]
        assert preview["forecast"]["baseline_categories"] == [
            {"path": [GROCERIES, "Supermarkets"], "living": True,
             "monthly_net": ["100.0000", "80.0000"], "average_net": "90.0000"},
            {"path": [LEISURE], "living": False,
             "monthly_net": ["100.0000", "0.0000"], "average_net": "50.0000"},
            {"path": [GROCERIES, "Supermarkets"], "living": False,
             "monthly_net": ["250.0000", "0.0000"], "average_net": "125.0000"},
        ]
        assert preview["assumptions"]["living_baseline_allocations"] == [
            {"category_ids": [root.id, parent.id, groceries.id], "net": "180.0000"},
        ]
        assert defaults.spending_lookback_months == 2


def test_automatic_living_remainder_survives_overspending_and_respects_manual_amount():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        category = Category(name=GROCERIES, parent=Category(name="Expenses"))
        account = Account(name="Test", institution=Institution.SPARKASSE, external_id="example")
        db.add_all([category, account])
        db.flush()
        defaults = MonthlyForecastDefaults(id=1, living_category_ids=[category.id], spending_lookback_months=2)
        db.add(defaults)
        for month, amount in [(2, 120), (3, 180), (4, 200)]:
            db.add(MonthlyPlan(month=date(2025, month, 1), coverage_confirmed=month < 4))
            db.add(Transaction(account=account, category=category, import_batch_id="batch",
                               source_uid=str(month), source_hash=str(month), amount=Decimal(-amount),
                               posting_date=date(2025, month, 15), original_description="Market",
                               status=TransactionStatus.BOOKED, is_finalized=True,
                               transaction_type=TransactionType.EXPENSE))
        db.flush()
        start = date(2025, 4, 1)
        def report(day):
            return month_report(db, start, date(2025, 4, day), private=True)
        assert Decimal(report(1)["forecast"]["remaining_living"]) == 150
        data = report(15)
        assert Decimal(data["forecast"]["remaining_living"]) == 75
        assert Decimal(data["forecast"]["expenses"]) == 275
        assert Decimal(data["assumptions"]["living_estimate"]) == 275
        assert "low" not in data["forecast"]["living_detail"]
        assert report(25)["forecast"]["living_detail"]["days"] == 15
        defaults.living_override = Decimal(240)
        assert Decimal(report(15)["forecast"]["remaining_living"]) == 40
        assert "living_detail" not in report(15)["forecast"]


def test_lookback_comparison_uses_only_preceding_months_and_selected_totals():
    from app.services.living_forecast import compare_windows
    covered = [date(2025, m, 1) for m in range(1, 10)]
    amounts = {m: {"daily": Decimal(m.month * 10)} for m in covered}
    activity = {"daily": {m: {1: Decimal(100)} for m in covered}}
    assert compare_windows(covered[:5], amounts, activity, 3) is None
    assert compare_windows(covered, {}, activity, 3) is None
    result = compare_windows(covered, amounts, activity, 3)
    scores = {x["window"]: x["mae"] for x in result["scores"]}
    assert result["recommended"] == 1
    assert scores[1] == "10.00" and scores[2] == "15.00"
    assert len(result["months"]) == 7
    amounts[date(2025, 10, 1)] = {"daily": Decimal(10000)}
    assert result == compare_windows(covered, amounts, activity, 3)


def test_omitting_a_branch_does_not_remove_its_actual_spending():
    from app.services.living_forecast import compare_windows
    months = [date(2025, m, 1) for m in range(1, 8)]
    amounts = {m: {"daily": Decimal(20), "care": Decimal(5)} for m in months}
    activity = {k: {m: {1: v[k]} for m, v in amounts.items()} for k in ("daily", "care")}
    scores = compare_windows(months, amounts, activity, 3, {"daily": ["Daily"], "care": ["Care"]})
    assert [row["delta"] for row in scores["impact"]] == ["20.00", "5.00"]


def test_forecast_error_includes_a_missed_new_expense():
    from collections import defaultdict
    from app.services.living_forecast import forecast_living
    months = [date(2025, m, 1) for m in range(1, 7)]
    series = {("Daily",): defaultdict(dict, {m: {1: 10} for m in months}),
              ("New",): defaultdict(dict, {months[-1]: {3: 40}})}
    total, detail = forecast_living(date(2025, 7, 1), None, months[-2:][::-1], months,
                                    2, series, {("Daily",)})
    assert total == 10 and detail["mae"] == "10.00"


def test_new_routine_counts_distinct_days_and_never_uses_later_bookings():
    from app.services.living_forecast import regular_activity
    prev, now = date(2025, 12, 1), date(2026, 1, 1)
    series = {prev: {12: 9}, now: {3: 6, 10: 0, 20: 3}}
    assert not regular_activity(series, [prev], now, 19)
    assert regular_activity(series, [prev], now, 20)
    earlier = date(2025, 11, 1)
    series[earlier] = {1: 5}
    assert not regular_activity(series, [earlier], now, 20)
    assert regular_activity(series, [earlier, prev], now, 0)


def test_current_pace_ignores_future_spending_and_limits_spikes():
    from app.services.living_forecast import adjust_pace
    prev, now = date(2025, 4, 1), date(2025, 5, 1)
    series = {prev: {1: 5, 4: 5, 9: 5}, now: {7: 1000, 25: 100}}
    assert adjust_pace(10, now, 7, [prev], series) == 10
    assert adjust_pace(10, now, 15, [prev], series) == 12
    series[now] = {1: 1}
    assert 0 < adjust_pace(10, now, 15, [prev], series) < 10


def test_walk_forward_rewards_consistent_early_purchases_without_seeing_future_days():
    from collections import defaultdict
    from app.services.living_forecast import forecast_living

    covered = [date(2025, m, 1) for m in range(1, 11)]
    month = date(2025, 11, 1)
    key = ("Supplies",)
    values = defaultdict(dict, {m: {2: 100} for m in covered})
    def run(day):
        return forecast_living(month, month.replace(day=day), covered[-2:][::-1],
                               covered, 2, {key: values}, {key})
    before = run(15)
    assert before[0] == 0
    assert before[1]["rows"][0]["method"] == "Month pattern"
    assert before[1]["samples"] == 8
    values[month][25] = 900
    assert run(15)[0] == before[0]
    assert run(30)[0] == 0


def test_rent_suggestion_uses_latest_amount_and_defaults_to_no_end():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        account = Account(name="Test account", institution=Institution.SPARKASSE, external_id="account")
        rows = [
            Transaction(
                account=account,
                import_batch_id="batch",
                source_uid=f"rent-{day}",
                source_hash="hash",
                posting_date=day,
                original_description="Miete",
                amount=Decimal(amount),
                status=TransactionStatus.BOOKED,
                transaction_type=TransactionType.EXPENSE,
            )
            for day, amount in (
                (date(2026, 6, 2), "-700"),
                (date(2026, 7, 1), "-700"),
                (date(2026, 9, 4), "-725.25"),
            )
        ]
        db.add_all(rows)
        db.flush()
        (rent,) = _recurring_candidates(rows)
        assert rent["kind"] == "fixed_cost"
        assert rent["expected_amount"] == "725.2500"
        assert rent["schedule"] == "calendar_monthly"
        assert rent["next_expected_date"] == "2026-10-04"
        assert rent["occurrences"] == 3
        assert rent["end_mode"] == "open"
        assert rent["remaining_installments"] is None


def test_calendar_billing_lines_find_monthly_membership_despite_breaks_and_separate_fees():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        account = Account(name="Test account", institution=Institution.SPARKASSE, external_id="account")
        rows = [
            Transaction(
                account=account,
                import_batch_id="batch",
                source_uid=f"gym-{day}",
                source_hash="hash",
                posting_date=day,
                original_description=f"Gym plan {line} · FOLGELASTSCHRIFT",
                amount=Decimal(amount),
                status=TransactionStatus.BOOKED,
                transaction_type=TransactionType.EXPENSE,
            )
            for day, amount, line in (
                (date(2026, 3, 2), "-6.25", "5.00 EUR 01.03.26-31.03.26/1,25 EUR 22.02.26-28.02.26"),
                (date(2026, 4, 1), "-20", "5.00 EUR 01.04.26-30.04.26/Servicepauschale 15 EUR 01.04.26"),
                (date(2026, 5, 4), "-13.04", "13.04 EUR 01.05.26-31.05.26"),
                (date(2026, 7, 1), "-35.50", "35.50 EUR 01.07.26-31.07.26"),
                (date(2026, 8, 3), "-35.50", "35.50 EUR 01.08.26-31.08.26"),
                (date(2026, 10, 1), "-50.50", "35.50 EUR 01.10.26-31.10.26/Servicepauschale 15 EUR 01.10.26"),
                (date(2026, 11, 2), "-50.50", "35,50 € 01.11.2026–30.11.2026/Servicepauschale 15 EUR 01.11.26"),
            )
        ]
        for row in rows:
            row.counterparty = "Gym operator"
        db.add_all(rows)
        db.flush()
        (gym,) = _recurring_candidates(rows)
        assert gym["kind"] == "subscription"
        assert gym["expected_amount"] == "35.5000"
        assert gym["amount_basis"] == "monthly_billing_line"
        assert gym["schedule"] == "calendar_monthly"
        assert gym["anchor_day"] == 1
        assert gym["next_expected_date"] == "2026-12-01"
        assert gym["occurrences"] == 7
        assert gym["source_transactions"][0]["amount"] == "-50.5000"
        assert len(gym["source_transactions"]) == 7
        assert _recurring_candidates(rows[:2]) == []
        for row in rows:
            row.original_description = row.original_description.removesuffix(" · FOLGELASTSCHRIFT")
        assert not any(
            candidate["amount_basis"] == "monthly_billing_line" for candidate in _recurring_candidates(rows)
        )


def test_legacy_monthly_and_explicit_day_intervals_have_distinct_forecasts():
    payment = RecurringPayment(
        expected_amount=Decimal("13"), cadence_days=30, active=True, confirmed=True,
        next_expected_date=date(2032, 6, 1), metadata_json={},
    )
    start, end = date(2032, 7, 1), date(2032, 8, 1)
    assert _recurring_out(payment)["metadata"]["schedule"] == "calendar_monthly"
    assert forecast_dates(payment, start, end) == [start]
    payment.metadata_json = {"schedule": "days"}
    assert _recurring_out(payment)["metadata"]["schedule"] == "days"
    assert forecast_dates(payment, start, end) == [start, date(2032, 7, 31)]


def test_fixed_interval_commitment_exposes_zero_remaining():
    payment = RecurringPayment(
        expected_amount=Decimal("12.49"),
        cadence_days=28,
        metadata_json={"schedule": "days", "end_mode": "installments", "remaining_installments": 0},
    )
    saved = _recurring_out(payment)
    assert saved["sync_version"] is None
    assert saved["cadence"] == "every 28 days"
    assert saved["end_mode"] == "installments"
    assert saved["remaining_installments"] == 0


def test_rename_commitment_normalizes_legacy_unknown_end():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        payment = RecurringPayment(
            display_name="Old label", expected_amount=Decimal("100"),
            next_expected_date=date(2027, 1, 1), confirmed=True,
            metadata_json={"candidate_id": "candidate:original", "end_mode": "unknown"},
        )
        db.add(payment)
        db.flush()
        assert _recurring_out(payment)["sync_version"]
        assert _recurring_out(payment)["end_mode"] == "open"

        updated = save_commitment_schedule(
            payment.id,
            CommitmentScheduleInput.model_validate({
                "display_name": "  New label  ", "schedule": "calendar_monthly", "end_mode": "unknown",
            }),
            db,
        )
        assert updated["display_name"] == "New label"
        assert updated["metadata"]["candidate_id"] == "candidate:original"
        assert updated["metadata"]["end_mode"] == "open"
        assert forecast_dates(payment, date(2027, 3, 1), date(2027, 4, 1)) == [date(2027, 3, 1)]


@pytest.mark.parametrize("automatic", [False, True])
def test_monthly_plan_excludes_matched_occurrence_and_private_fields(automatic):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    month = date(2027, 2, 1)
    with Session(engine) as db:
        db.add(MonthlyPlan(month=month, income_override=Decimal(0), living_override=Decimal(0)))
        db.add(
            Transaction(
                id="internal-id",
                account_id="account",
                import_batch_id="batch",
                source_uid="bank-id",
                source_hash="hash",
                posting_date=date(2027, 2, 2),
                merchant_id="merchant",
                amount=Decimal("-20"),
                status=TransactionStatus.BOOKED,
                is_finalized=True,
                transaction_type=TransactionType.EXPENSE,
                original_description="Private purchase",
            )
        )
        db.add(
            RecurringPayment(
                display_name="Private payee",
                merchant_id="merchant",
                expected_amount=Decimal(20),
                cadence_days=28,
                next_expected_date=date(2027, 2, 2),
                active=True,
                confirmed=True,
                metadata_json={} if automatic else {"matched_transactions": {"2027-02-02": "internal-id"}},
            )
        )
        db.flush()
        report = month_report(db, month, date(2027, 2, 5))
        assert report["actual"]["net"] == report["forecast"]["expenses"] == "20.0000"
        assert report["actual"]["recurring"] == "20.0000"
        assert report["forecast"]["due"] == []
        assert report["forecast"]["surplus"] == "-20.0000"
        assert "transactions" not in report
        assert "Private payee" not in repr(report)
        assert "internal-id" not in repr(report)
        private = month_report(db, month, date(2027, 2, 5), private=True)
        assert private["forecast"]["matched"][0]["transaction_id"] == "internal-id"
        assert private["forecast"]["matched"][0]["automatic"] is automatic
        assert private["transactions"][0]["allocations"][0]["bucket"] == "commitments"

        if automatic:
            db.add(RecurringPayment(
                display_name="Other installment",
                merchant_id="merchant",
                expected_amount=Decimal(20),
                cadence_days=28,
                next_expected_date=date(2027, 2, 2),
                active=True,
                confirmed=True,
            ))
            db.flush()
            ambiguous = month_report(db, month, date(2027, 2, 5))
            assert len(ambiguous["forecast"]["due"]) == 2
            assert ambiguous["forecast"]["matched"] == []


def test_rent_matches_changed_payee_with_same_account_amount_and_category():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        root = Category(name="Expenses")
        rent = Category(name=RENT, parent=root)
        deposit = Category(name=RENTAL_DEPOSIT, parent=root)

        def debit(key, day, category=rent, account_id="checking", merchant_id="new-payee"):
            return Transaction(
                id=key, account_id=account_id, merchant_id=merchant_id, posting_date=day,
                import_batch_id="batch", source_uid=key, source_hash=key,
                amount=Decimal("-725.25"), original_description="Booked debit",
                status=TransactionStatus.BOOKED, is_finalized=True,
                transaction_type=TransactionType.EXPENSE, category=category,
            )

        current = date(2026, 11, 1)
        db.add_all([
            debit("old-rent", date(2026, 9, 4), merchant_id="old-payee"),
            debit("new-rent", date(2026, 11, 2)),
            debit("rental-deposit", date(2026, 11, 2), category=deposit),
            debit("other-account-rent", date(2026, 11, 2), account_id="other"),
            RecurringPayment(
                display_name="Apartment", merchant_id="old-payee", expected_amount=Decimal("725.25"),
                cadence_days=30, next_expected_date=date(2026, 10, 4), active=True, confirmed=True,
                metadata_json={"schedule": "calendar_monthly", "anchor_day": 4, "kind": "fixed_cost",
                               "matched_transactions": {"2026-09-04": "old-rent"}},
            ),
        ])
        db.flush()
        for today in (date(2026, 11, 6), date(2026, 12, 1)):
            report = month_report(db, current, today, private=True)
            assert report["forecast"]["matched"] == [{
                "name": "Apartment", "due": "2026-11-04", "booked_date": "2026-11-02",
                "amount": "725.2500", "automatic": True, "transaction_id": "new-rent",
            }]
            assert report["forecast"]["scheduled_expenses"] == "0.0000"
            assert report["actual"]["recurring"] == "725.2500"
            assert report["actual"]["other_expenses"] == "1450.5000"

        db.add(debit("ambiguous-rent", date(2026, 11, 3), merchant_id="other-payee"))
        db.flush()
        ambiguous = month_report(db, current, date(2026, 11, 6), private=True)
        assert ambiguous["forecast"]["matched"] == []
        assert ambiguous["forecast"]["scheduled_expenses"] == "725.2500"
        payment = db.scalar(select(RecurringPayment))
        payment.active = False
        payment.metadata_json = {**payment.metadata_json, "archived": True}
        db.flush()
        past = month_report(db, date(2026, 9, 1), date(2026, 12, 2), private=True)
        assert past["forecast"]["matched"][0]["transaction_id"] == "old-rent"
        assert past["commitments"] == []
        assert not month_report(db, current, date(2026, 11, 6))["forecast"]["due"]


def test_calendar_and_fixed_day_schedules_have_different_month_boundaries():
    payment = RecurringPayment(
        next_expected_date=date(2027, 1, 31),
        cadence_days=28,
        active=True,
        confirmed=True,
        metadata_json={"schedule": "calendar_monthly", "remaining_installments": 3},
    )
    assert forecast_dates(payment, date(2027, 2, 1), date(2027, 4, 1)) == [
        date(2027, 2, 28),
        date(2027, 3, 31),
    ]
    payment.next_expected_date = date(2027, 1, 2)
    payment.metadata_json = {"schedule": "days", "remaining_installments": 2}
    assert forecast_dates(payment, date(2027, 1, 1), date(2027, 2, 1)) == [
        date(2027, 1, 2),
        date(2027, 1, 30),
    ]
    assert forecast_dates(payment, date(2027, 2, 1), date(2027, 3, 1)) == []
    payment.active = False
    assert forecast_dates(payment, date(2027, 1, 1), date(2027, 2, 1)) == []


def test_confirmed_schedule_is_excluded_from_selected_living_category_and_history():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        rent = Category(name="Rent")
        db.add(rent)
        db.flush()
        db.add_all([
            MonthlyPlan(month=date(2026, 10, 1), coverage_confirmed=True, living_category_ids=[rent.id]),
            RecurringPayment(
                display_name="Rent", merchant_id="landlord", expected_amount=Decimal("500"),
                next_expected_date=date(2026, 12, 3), confirmed=True, active=True,
                metadata_json={"schedule": "calendar_monthly"},
            ),
        ])
        for day in (date(2026, 10, 5), date(2026, 12, 2)):
            db.add(Transaction(
                account_id="account", import_batch_id="batch", source_uid=f"rent-{day}",
                source_hash="hash", merchant_id="landlord", posting_date=day,
                original_description="Rent", amount=Decimal("-500"), category=rent,
                status=TransactionStatus.BOOKED, is_finalized=True, transaction_type=TransactionType.EXPENSE,
            ))
        db.flush()
        future = month_report(db, date(2026, 12, 1), date(2026, 11, 30))
        assert future["forecast"]["remaining_living"] == "0.0000"
        assert future["forecast"]["scheduled_expenses"] == "500.0000"
        assert future["forecast"]["expenses"] == "500.0000"

        booked = month_report(db, date(2026, 12, 1), date(2026, 12, 2))
        assert booked["actual"]["living"] == "0.0000"
        assert booked["actual"]["recurring"] == "500.0000"
        assert booked["forecast"]["scheduled_expenses"] == "0.0000"
        assert booked["forecast"]["expenses"] == "500.0000"


def test_linked_partial_refund_uses_original_split_in_refund_month():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        common = {
            "account_id": "account",
            "import_batch_id": "batch",
            "source_hash": "hash",
            "original_description": "Bank record",
            "status": TransactionStatus.BOOKED,
        }
        purchase = Transaction(
            **common,
            source_uid="purchase",
            posting_date=date(2027, 1, 30),
            amount=Decimal(-100),
            transaction_type=TransactionType.EXPENSE,
            raw_metadata={"transaction_id": "reference"},
            splits=[
                TransactionSplit(category=Category(name="Groceries"), amount=Decimal(70)),
                TransactionSplit(category=Category(name="Household"), amount=Decimal(30)),
            ],
        )
        refund = Transaction(
            **common,
            source_uid="refund",
            posting_date=date(2027, 2, 1),
            amount=Decimal(20),
            transaction_type=TransactionType.REFUND,
            raw_metadata={"reference_transaction_id": "reference"},
        )
        db.add_all([purchase, refund])
        db.flush()
        assert reconcile_refunds(db) == 1
        assert refund.classification_evidence["original_transaction_id"] == purchase.id
        assert {category.name: amount for category, amount in spending_parts(refund)} == {
            "Groceries": Decimal(-14),
            "Household": Decimal(-6),
        }
        assert month_report(db, date(2027, 1, 1), date(2027, 3, 2))["actual"]["net"] == "100.0000"
        assert month_report(db, date(2027, 2, 1), date(2027, 3, 2))["actual"]["net"] == "-20.0000"
def test_month_end_balance_combines_current_accounts_with_only_unbooked_cash_flow():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        today = date(2026, 12, 12)
        bank = Account(
            name="Bank", institution=Institution.SPARKASSE, external_id="bank",
            current_balance=Decimal("1000"), balance_as_of=date(2026, 11, 30),
        )
        db.add_all([
            bank,
            Account(name="Wallet", institution=Institution.MANUAL, external_id="wallet",
                    current_balance=Decimal("100"), balance_as_of=date(2026, 12, 8)),
            Account(name="USD wallet", institution=Institution.MANUAL, external_id="usd", currency="USD",
                    current_balance=Decimal("4000")),
            Account(name="Old", institution=Institution.MANUAL, external_id="old", is_archived=True,
                    current_balance=Decimal("4000")),
            MonthlyForecastDefaults(id=1, income_override=Decimal("300"), living_override=Decimal("50")),
            MonthlyPlan(month=date(2027, 1, 1), living_override=Decimal("400")),
        ])
        for day, amount, kind, finalized in (
            (5, "200", TransactionType.INCOME, True),
            (7, "-30", TransactionType.EXPENSE, True),
            (9, "-100", TransactionType.EXPENSE, False),
        ):
            db.add(Transaction(
                account=bank, import_batch_id="batch", source_uid=f"balance-{day}", source_hash=f"balance-{day}",
                posting_date=date(2026, 12, day), original_description="Balance test",
                amount=Decimal(amount), status=TransactionStatus.BOOKED if finalized else TransactionStatus.PENDING,
                transaction_type=kind, is_finalized=finalized,
            ))
        db.flush()

        def summarize(month):
            forecast = month_report(db, month, today)["forecast"]
            return monthly_balance_summary(db, month, today, forecast)

        december = summarize(date(2026, 12, 1))
        assert december["current"] == "1270.0000"
        assert december["other_currency_accounts"] == 1
        assert december["change_from_current"] == "50.0000"
        assert december["month_end"] == "1320.0000"
        january = summarize(date(2027, 1, 1))
        assert january["change_from_current"] == "-50.0000"
        assert january["month_end"] == "1220.0000"
        november = summarize(date(2026, 11, 1))
        assert november["month_end"] == "1000.0000"
        assert november["month_end_known_accounts"] == 1
        db.add(Account(name="Missing", institution=Institution.MANUAL, external_id="missing"))
        db.flush()
        incomplete = summarize(date(2026, 12, 1))
        assert incomplete["current"] == "1270.0000"
        assert incomplete["current_known_accounts"] == 2
        assert incomplete["owned_accounts"] == 3
        assert incomplete["month_end"] is None


@pytest.mark.parametrize("case,expected", [
    ("cent", True), ("two_cents", False), ("name", True), ("history", True),
    ("wrong_account", False), ("wrong_party", False), ("disabled", False),
    ("ambiguous", False), ("late", False), ("installment", True), ("unrelated", False),
])
def test_payment_evidence_and_cash_flow(case, expected):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    month = date(2027, 1, 1)
    with Session(engine) as db:
        db.add(MonthlyPlan(month=month, living_override=Decimal(0)))
        category = Category(name="Tickets", parent=Category(name="Events"))
        db.add(category)
        db.flush()

        def charge(key, day, value, merchant="shop", account="bank", party="Shop Ltd"):
            db.add(Transaction(
                id=key, account_id=account, import_batch_id="batch", source_uid=key, source_hash=key,
                posting_date=day, merchant_id=merchant, amount=-Decimal(value), category=category,
                counterparty=party, original_description="Insurer contract 123",
                status=TransactionStatus.BOOKED, is_finalized=True, transaction_type=TransactionType.EXPENSE,
            ))

        metadata = {"kind": "subscription", "schedule": "calendar_monthly"}
        merchant = "shop"
        price = "19.99"
        if case in {"history", "wrong_account", "wrong_party"}:
            metadata["matched_transactions"] = {"2026-11-02": "a", "2026-12-02": "b"}
            charge("a", date(2026, 11, 2), "25")
            charge("b", date(2026, 12, 2), "25")
            price = "25"
            merchant = "changed"
        if case in {"name", "installment", "unrelated"}:
            merchant, price = None, "20"
            if case != "name":
                metadata.update(kind="installment", category_id=category.id if case == "installment" else None)
        if case == "two_cents":
            price = "19.98"
        if case == "disabled":
            metadata["automatic_matching"] = False
        if case == "ambiguous":
            charge("second", month, price)
        charge("booked", date(2027, 1, 6 if case == "late" else 2), price,
               merchant or "processor", "other" if case == "wrong_account" else "bank",
               "Another" if case == "wrong_party" else "Shop Ltd")
        db.add(RecurringPayment(
            display_name="Insurer" if case == "name" else "Sample plan",
            merchant_id=None if merchant is None else "shop", expected_amount=Decimal(20),
            cadence_days=30, next_expected_date=date(2027, 1, 2), active=True, confirmed=True,
            metadata_json=metadata,
        ))
        db.flush()
        report = month_report(db, month, date(2027, 1, 7), private=True)
        forecast = report["forecast"]
        assert bool(forecast["matched"]) == expected
        assert Decimal(forecast["remaining_expenses"]) == (0 if expected else 20)
        assert Decimal(forecast["expenses"]) == Decimal(report["actual"]["net"]) + (0 if expected else 20)
        if case == "ambiguous":
            assert forecast["due"][0]["ambiguous"]


def test_early_payment_booked_once_across_year_boundary():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        today = date(2026, 12, 31)
        db.add_all([
            Transaction(account_id="bank", import_batch_id="batch", source_uid="one", source_hash="one",
                        merchant_id="shop", amount=Decimal("-20"), posting_date=today,
                        original_description="Early", status=TransactionStatus.BOOKED,
                        is_finalized=True, transaction_type=TransactionType.EXPENSE),
            RecurringPayment(display_name="Monthly", merchant_id="shop", expected_amount=Decimal(20),
                             cadence_days=30, next_expected_date=date(2027, 1, 2), active=True,
                             confirmed=True, metadata_json={"schedule": "calendar_monthly"}),
        ])
        db.flush()
        dec = month_report(db, date(2026, 12, 1), today)
        jan = month_report(db, date(2027, 1, 1), today)
        assert dec["actual"]["recurring"] == "20.0000"
        assert len(dec["forecast"]["matched"]) == 1
        assert jan["forecast"]["matched"] == jan["forecast"]["due"] == []
