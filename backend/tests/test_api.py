from __future__ import annotations

from datetime import date
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient

from app.services.monthly import shift_month


def test_what_if_compares_saved_expenses_without_changing_the_monthly_plan(client: TestClient) -> None:
    start = shift_month(date.today(), 24)
    months = [shift_month(start, i).strftime("%Y-%m") for i in range(5)]
    for month in months:
        response = client.put(
            f"/api/monthly-plan/{month}",
            json={"income_override": "120", "living_override": "50"},
        )
        assert response.status_code == 200
    before = client.get("/api/monthly-plan", params={"month": months[0]}).json()["forecast"]

    def create(**values):
        response = client.post("/api/what-if", json=values)
        assert response.status_code == 201, response.text
        return response.json()

    concert = create(name="Concert", amount="80", first_payment=f"{months[0]}-10", schedule="once")
    guitar = create(name="Guitar", amount="10", first_payment=f"{months[0]}-31"
                    if start.month in (1, 3, 5, 7, 8, 10, 12) else f"{months[0]}-28",
                    schedule="monthly", payment_count=2, interval_months=2)
    ongoing = create(name="Membership", amount="5", first_payment=f"{months[1]}-01", schedule="monthly")

    def projection():
        response = client.get("/api/what-if", params={"month": months[0], "months": 5})
        assert response.status_code == 200, response.text
        return response.json()

    data = projection()
    assert [row["scenario_cost"] for row in data["months"]] == [
        "90.0000", "5.0000", "15.0000", "5.0000", "5.0000",
    ]
    assert [row["remaining"] for row in data["months"]] == [
        "-20.0000", "65.0000", "55.0000", "65.0000", "65.0000",
    ]
    assert next(p for p in data["months"][2]["payments"] if p["id"] == guitar["id"])["payment_number"] == 2
    assert client.patch(f"/api/what-if/{concert['id']}", json={"enabled": False}).status_code == 200
    assert projection()["months"][0]["remaining"] == "60.0000"
    assert client.put(f"/api/what-if/{guitar['id']}", json={**guitar, "amount": "12.55"}).status_code == 200
    assert projection()["months"][2]["scenario_cost"] == "17.5500"
    assert client.put(f"/api/monthly-plan/{months[3]}", json={"income_override": None}).status_code == 200
    assert projection()["months"][3]["remaining"] is None
    assert client.post("/api/what-if", json={**concert, "payment_count": 2}).status_code == 422
    for item in (concert, guitar, ongoing):
        assert client.delete(f"/api/what-if/{item['id']}").status_code == 204
    assert projection()["expenses"] == []
    assert client.get("/api/monthly-plan", params={"month": months[0]}).json()["forecast"] == before


def test_offline_changes_respect_desktop_edits_and_deletions(client: TestClient):
    category = next(c for c in client.get("/api/categories").json() if c["name"] == "Groceries")
    cases = [
        ("budgets", {"category_id": category["id"], "month": "2030-01-01", "amount": "25"},
         {"category_id": category["id"], "month": "2030-01-01", "amount": "40"}),
        ("savings-goals", {"name": "Example", "target_amount": "120"}, {"current_amount": "12"}),
        ("recurring-payments", {"display_name": "Example", "expected_amount": "15"}, {"active": False}),
    ]
    for kind, create, patch in cases:
        item = client.post(f"/api/{kind}", json=create).json()
        url = f"/api/mobile/changes/{kind}/{item['id']}"
        edit = {**patch, "sync_version": item["sync_version"]}
        accepted = client.post(url, json=edit)
        assert accepted.status_code == 200, accepted.text
        assert client.post(url, json=edit).status_code == 409
        assert client.delete(f"/api/{kind}/{item['id']}").status_code == 204
        edit["sync_version"] = accepted.json()["sync_version"]
        assert client.post(url, json=edit).status_code == 409


def test_recurring_removal_is_reversible_and_duplicate_confirmation_is_rejected(client: TestClient) -> None:
    payload = {
        "display_name": "Test recurring payment", "expected_amount": "12.30", "currency": "EUR",
        "active": True, "confirmed": True,
        "metadata": {"candidate_id": "test-series", "matched_transactions": {"2026-11-03": "test-row"}},
    }
    created = client.post("/api/recurring-payments", json=payload)
    assert created.status_code == 201, created.text
    payment_id = created.json()["id"]
    duplicate = client.post("/api/recurring-payments", json={
        **payload, "display_name": "Different payment name",
        "metadata": {**payload["metadata"], "candidate_id": "test-series-changed"},
    })
    assert duplicate.status_code == 409
    assert client.delete(f"/api/recurring-payments/{payment_id}").status_code == 204
    assert all(row["id"] != payment_id for row in client.get("/api/recurring-payments?include_candidates=false").json())
    archived = next(row for row in client.get("/api/recurring-payments?include_candidates=false&include_archived=true").json()
                    if row["id"] == payment_id)
    assert archived["status"] == "archived"
    assert archived["metadata"]["matched_transactions"] == payload["metadata"]["matched_transactions"]
    restored = client.patch(f"/api/recurring-payments/{payment_id}", json={"active": True}).json()
    assert restored["status"] == "active"
    assert client.delete(f"/api/recurring-payments/{payment_id}").status_code == 204


def test_recurring_budget_limits_allow_single_month_override_and_delete(client: TestClient) -> None:
    groceries = next(item for item in client.get("/api/categories").json() if item["name"] == "Groceries")
    default = {"category_id": groceries["id"], "month": "2027-03-01", "amount": "300", "repeat_monthly": True}
    response = client.post("/api/budgets", json=default)
    assert response.status_code == 201, response.text
    category_id = response.json()["id"]
    response = client.put("/api/budget-limit/2027-03", json={"amount": "1200", "repeat_monthly": True})
    assert response.status_code == 200 and response.json()["amount"] == "1200.0000"

    def effective_budget(month: str):
        return client.get("/api/budgets", params={"month": month}).json()

    def overall(month: str):
        return client.get("/api/budget-limit", params={"month": month}).json()

    (april,) = effective_budget("2027-04")
    assert (april["month"], april["source_month"], april["amount"]) == ("2027-04-01", "2027-03-01", "300.0000")
    april = client.post("/api/budgets", json={**default, "month": "2027-04-01", "amount": "250", "repeat_monthly": False})
    assert april.status_code == 201 and effective_budget("2027-04")[0]["amount"] == "250.0000"
    assert effective_budget("2027-05")[0]["amount"] == "300.0000"
    assert overall("2027-04")["amount"] == "1200.0000"
    assert client.put("/api/budget-limit/2027-04", json={"amount": "800"}).status_code == 200
    assert overall("2027-04")["amount"] == "800.0000"
    assert overall("2027-05")["amount"] == "1200.0000"
    assert client.delete("/api/budget-limit/2027-04").status_code == 204
    assert overall("2027-04")["amount"] == "1200.0000"
    assert client.delete("/api/budget-limit/2027-03").status_code == 204
    assert overall("2027-05")["amount"] is None
    assert client.delete("/api/budgets/" + april.json()["id"]).status_code == 204
    assert effective_budget("2027-04")[0]["amount"] == "300.0000"
    assert client.delete("/api/budgets/" + category_id).status_code == 204
    assert effective_budget("2027-04") == []


def test_forecast_defaults_and_independent_month_overrides(client: TestClient) -> None:
    category_id = next(c["id"] for c in client.get("/api/categories").json() if c["name"] == "Groceries")
    values = {
        "income_override": "1500", "living_override": "350", "living_category_ids": [category_id],
        "income_lookback_months": 2, "spending_lookback_months": 5,
    }

    def settings(month: str):
        response = client.get("/api/monthly-plan", params={"month": month})
        assert response.status_code == 200
        return response.json()["assumptions"]

    saved = client.put("/api/forecast-settings", json=values)
    assert saved.status_code == 200, saved.text
    preview_input = {"month": "2090-02", "window": 2, "category_ids": []}
    preview = client.post("/api/forecast-settings/living-preview", json=preview_input)
    assert preview.status_code == 200 and preview.json()["total"] == "0.0000"
    manual = client.post("/api/forecast-settings/living-preview", json={**preview_input, "override": "80"})
    assert manual.json()["total"] == "80.0000"
    for bad in ({"window": 0}, {"override": -1}, {"category_ids": ["unknown"]}):
        assert client.post("/api/forecast-settings/living-preview", json={**preview_input, **bad}).status_code == 422
    expected = {**values, "income_override": "1500.0000", "living_override": "350.0000"}
    for month in ("2027-01", "2027-02"):
        assert all(settings(month)[field] == value for field, value in expected.items())

    january_values = {
        "income_override": None, "living_override": "0", "living_category_ids": None,
        "income_lookback_months": 4, "spending_lookback_months": 6,
        "planned_one_off": "54",
    }
    january = client.put("/api/monthly-plan/2027-01", json=january_values)
    assert january.status_code == 200, january.text
    assert client.put("/api/forecast-settings", json={**values, "income_override": "1800"}).status_code == 200
    assert settings("2027-02")["income_override"] == "1800.0000"
    assert settings("2027-02")["living_category_ids"] == [category_id]
    january_settings = settings("2027-01")
    assert not january_settings["inherit_income_override"]
    assert january_settings["income_override"] is None
    assert january_settings["living_override"] == "0.0000"
    assert january_settings["living_category_ids"] is None
    assert january_settings["spending_lookback_months"] == 6
    assert january_settings["income_lookback_months"] == 4
    restored = client.put("/api/monthly-plan/2027-01", json={
        "inherit_income_override": True, "inherit_living_override": True, "inherit_living_categories": True,
        "income_lookback_months": None, "spending_lookback_months": None,
    }).json()["assumptions"]
    assert restored["income_override"] == "1800.0000"
    assert restored["living_override"] == "350.0000"
    assert restored["living_category_ids"] == [category_id]
    assert restored["income_lookback_months"] == 2 and restored["spending_lookback_months"] == 5
    assert restored["planned_one_off"] == "54.0000"


def test_import_preview_confirm_and_overlap_deduplication(
    client: TestClient, fixtures_dir: Path
) -> None:
    assert client.get("/api/health").json() == {"status": "ok"}
    assert len(client.get("/api/categories").json()) >= 23

    content = (fixtures_dir / "revolut.csv").read_bytes()
    first_preview = client.post(
        "/api/imports/preview",
        files={"files": ("revolut.csv", content, "text/csv")},
    )
    assert first_preview.status_code == 200, first_preview.text
    preview = first_preview.json()
    assert preview["summary"]["record_count"] == 3
    assert preview["summary"]["finalized_count"] == 1
    assert preview["duplicate_count"] == 0

    confirmation = client.post(f"/api/imports/{preview['batch_id']}/confirm")
    assert confirmation.status_code == 200, confirmation.text
    assert confirmation.json()["imported"] == 3

    overview = client.get("/api/dashboard/overview", params={"month": "2026-11"})
    assert overview.status_code == 200
    assert overview.json()["monthly_expenses"] == "20.0000"
    assert overview.json()["monthly_income"] == "0.0000"

    overlap_preview = client.post(
        "/api/imports/preview",
        files={"files": ("revolut.csv", content, "text/csv")},
    ).json()
    assert overlap_preview["duplicate_count"] == 3
    overlap_confirmation = client.post(f"/api/imports/{overlap_preview['batch_id']}/confirm")
    assert overlap_confirmation.status_code == 200
    assert overlap_confirmation.json()["imported"] == 0
    assert overlap_confirmation.json()["skipped_duplicates"] == 3

    transactions = client.get("/api/transactions").json()
    assert transactions["total"] == 3
    assert sum(item["is_finalized"] for item in transactions["items"]) == 1
    amounts = sorted(Decimal(item["amount"]) for item in transactions["items"])
    for direction, expected in (("asc", amounts), ("desc", amounts[::-1])):
        for page, amount in enumerate(expected, start=1):
            sorted_page = client.get("/api/transactions", params={
                "page": page, "page_size": 1, "sort_by": "amount", "sort_direction": direction,
            }).json()
            assert sorted_page["total"] == 3
            assert [Decimal(item["amount"]) for item in sorted_page["items"]] == [amount]

    booked = next(item for item in transactions["items"] if item["is_finalized"])
    groceries = next(
        item for item in client.get("/api/categories").json() if item["name"] == "Groceries"
    )
    corrected = client.patch(
        f"/api/transactions/{booked['id']}",
        json={
            "category_id": groceries["id"],
            "needs_review": False,
            "remember_category": True,
            "user_note": "Weekly groceries",
        },
    )
    assert corrected.status_code == 200, corrected.text
    assert corrected.json()["classification_source"] == "manual"
    assert corrected.json()["classification_confidence"] == "1.0000"
    assert corrected.json()["user_note"] == "Weekly groceries"
    sync_url = f"/api/mobile/changes/transactions/{booked['id']}"
    stale = {"sync_version": booked["sync_version"], "user_note": "Older phone note"}
    assert client.post(sync_url, json=stale).status_code == 409
    latest = client.get(f"/api/transactions/{booked['id']}").json()
    assert latest["user_note"] == "Weekly groceries"
    edit = {"sync_version": latest["sync_version"], "user_note": "Updated on phone"}
    assert client.post(sync_url, json=edit).json()["user_note"] == "Updated on phone"
    assert client.post(sync_url, json=edit).status_code == 409

    learned_content = content.replace(
        b"2026-11-01 10:00:00,2026-11-01 10:02:00,Sample Grocer,-20.00",
        b"2026-11-10 10:00:00,2026-11-10 10:02:00,Sample Grocer,-12.00",
    )
    learned_preview = client.post(
        "/api/imports/preview",
        files={"files": ("learned.csv", learned_content, "text/csv")},
    ).json()
    learned_confirmation = client.post(f"/api/imports/{learned_preview['batch_id']}/confirm")
    assert learned_confirmation.status_code == 200, learned_confirmation.text

    learned = next(
        item
        for item in client.get("/api/transactions").json()["items"]
        if item["amount"] == "-12.0000"
    )
    assert learned["category_name"] == "Groceries"
    assert learned["classification_source"] == "user_rule"
    assert learned["classification_confidence"] == "0.9900"
    assert learned["needs_review"] is False

    insights = client.get(
        f"/api/categories/{groceries['id']}/insights",
        params={"date_from": "2026-11-01", "date_to": "2026-11-30"},
    )
    assert insights.status_code == 200, insights.text
    assert insights.json()["total_spent"] == "32.0000"
    assert insights.json()["transaction_count"] == 2
    assert insights.json()["merchants"][0]["merchant"] == "Sample Grocer"

    unknown_content = content.replace(
        b"2026-11-01 10:00:00,2026-11-01 10:02:00,Sample Grocer,-20.00",
        b"2026-11-12 10:00:00,2026-11-12 10:02:00,Mystery Merchant,-7.00",
    )
    unknown_preview = client.post(
        "/api/imports/preview",
        files={"files": ("unknown.csv", unknown_content, "text/csv")},
    ).json()
    assert client.post(f"/api/imports/{unknown_preview['batch_id']}/confirm").status_code == 200
    queue = client.get("/api/classification/merchant-queue").json()
    mystery = next(item for item in queue["items"] if item["merchant"] == "Mystery Merchant")
    assignment = client.post(
        f"/api/classification/merchants/{mystery['merchant_id']}",
        json={"category_id": groceries["id"], "apply_to_history": True},
    )
    assert assignment.status_code == 200, assignment.text
    assert assignment.json()["updated"] == 1
    assert all(
        item["category_name"] == "Groceries" and item["needs_review"] is False
        for item in client.get("/api/transactions", params={"search": "Mystery Merchant"}).json()[
            "items"
        ]
    )

    header = content.splitlines()[0]
    row_prefix = b"Card Payment,Current,"
    known_rows = b"\n".join(
        [
            header,
            row_prefix
            + b"2026-11-13 10:00:00,2026-11-13 10:01:00,eDreams,-75.00,"
            + b"0.00,EUR,COMPLETED,900.00",
            row_prefix
            + b"2026-11-14 10:00:00,2026-11-14 10:01:00,Campus Mensa,"
            + b"-3.50,0.00,EUR,COMPLETED,896.50",
            row_prefix
            + b"2026-11-15 10:00:00,2026-11-15 10:01:00,Too Good To Go,-4.99,"
            + b"0.00,EUR,COMPLETED,891.51",
            row_prefix
            + b"2026-11-16 10:00:00,2026-11-16 10:01:00,ChatGPT Plus Subscription,"
            + b"-16.00,0.00,EUR,COMPLETED,875.51",
        ]
    )
    known_preview = client.post(
        "/api/imports/preview",
        files={"files": ("known.csv", known_rows, "text/csv")},
    ).json()
    assert client.post(f"/api/imports/{known_preview['batch_id']}/confirm").status_code == 200
    expected_categories = {
        "eDreams": "Online Travel Booking",
        "Campus Mensa": "University Meals",
        "Too Good To Go": "Food Rescue",
        "ChatGPT Plus Subscription": "AI & Software",
    }
    for description, category_name in expected_categories.items():
        result = client.get("/api/transactions", params={"search": description}).json()
        assert any(item["category_name"] == category_name for item in result["items"])

    recurring = client.get("/api/recurring-payments").json()
    assert any(item.get("kind") == "subscription" for item in recurring)
    assert client.get("/api/planning/opportunities").status_code == 200

    refund_rows = b"\n".join(
        [
            header,
            row_prefix
            + b"2026-11-17 10:00:00,2026-11-17 10:01:00,BlaBlaCar,-12.49,"
            + b"0.00,EUR,COMPLETED,863.02",
            b"Card Refund,Current,2026-11-18 10:00:00,2026-11-18 10:01:00,"
            + b"BlaBlaCar,12.49,0.00,EUR,COMPLETED,875.51",
        ]
    )
    refund_preview = client.post(
        "/api/imports/preview",
        files={"files": ("refund.csv", refund_rows, "text/csv")},
    ).json()
    assert client.post(f"/api/imports/{refund_preview['batch_id']}/confirm").status_code == 200
    refund_items = client.get("/api/transactions", params={"search": "BlaBlaCar"}).json()["items"]
    original = next(item for item in refund_items if item["amount"] == "-12.4900")
    assert "fully_refunded" in original["tags"]
    assert original["needs_review"] is False
    analytics = client.get(
        "/api/analytics",
        params={"date_from": "2026-11-17", "date_to": "2026-11-18"},
    ).json()
    assert all(item["merchant"] != "BlaBlaCar" for item in analytics["merchants"])
