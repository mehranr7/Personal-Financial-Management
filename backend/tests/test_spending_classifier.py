from datetime import UTC, date, datetime, timedelta
from dataclasses import replace
from decimal import Decimal

import pytest

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.api import assign_merchant_category
from app.config import get_settings
from app.db import Base
from app.importers.base import NormalizedTransaction, ParsedImport
from app.models import Category, Institution, MLModelRun, MonthlyPlan, RecurringPayment, ReviewStatus, Transaction, TransactionSplit, TransactionStatus, TransactionType, TransferLink
from app.schemas import MerchantCategoryAssignment
from app.services import spending_classifier
from app.services.categorization import enforce_multi_category_safety
from app.services.imports import confirm_batch, create_preview
from app.services.monthly import month_report
from app.services.purchase_evidence import purchase_path, supports_detail
from app.services.taxonomy_upgrade import rebuild_spending_taxonomy
from app.taxonomy import CARE, CLOTHING, DIGITAL, DINING, EDUCATION, ELECTRONICS, GROCERIES, HEALTH, HOME, RENTAL_DEPOSIT, TRANSPORT, FITNESS, LEISURE, RENT, TRAVEL, ensure_category_path


def test_import_reconciles_the_candidate_link_with_autoflush_disabled(monkeypatch):
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    outgoing = NormalizedTransaction(
        institution=Institution.REVOLUT, format_key="revolut", account_external_id="own-checking",
        account_name="Checking", source_uid="outgoing", posting_date=date(2026, 12, 1),
        amount=Decimal("-20"), currency="EUR", description="Open banking transfer",
        status=TransactionStatus.BOOKED, transaction_type=TransactionType.TRANSFER,
    )
    incoming = replace(outgoing, source_uid="incoming", account_external_id="own-wallet",
                       account_name="Wallet", amount=Decimal("20"), description="Open banking deposit")
    with Session(engine, autoflush=False) as db:
        parsed = ParsedImport("revolut", Institution.REVOLUT, [outgoing, incoming])
        preview = create_preview(db, [("transfer.csv", "transfer-sha", parsed)])
        result = confirm_batch(db, preview["batch_id"])
        assert result["imported"] == 2
        assert result["transfer_candidates"] == result["internal_transfers_reconciled"] == 1
        (link,) = db.scalars(select(TransferLink)).all()
        assert link.status == "confirmed"


def test_import_assigns_evidence_paths_and_accepts_only_compatible_model_details(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    rules = tmp_path / "example.json"
    rules.write_text('{"household_stores": ["KiK", "Woolworth"]}')
    monkeypatch.setattr(get_settings(), "private_rules_path", rules)

    def predictions(db, candidates):
        return {
            tx.id: (
                ["Expenses", DINING, "University Dining", "South campus"]
                if tx.original_description.startswith("Mensa")
                else ["Expenses", GROCERIES, "Supermarkets", "ALDI"],
                0.99,
            )
            for tx in candidates
        }

    monkeypatch.setattr(spending_classifier, "_student_details", predictions)
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    transactions = [
        NormalizedTransaction(
            institution=Institution.REVOLUT, format_key="revolut", account_external_id="account",
            account_name="Checking", source_uid=str(index), posting_date=date(2026, 11, 1) + timedelta(days=index - 1),
            amount=Decimal("-20"), currency="EUR", description=description,
            status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
            metadata=metadata,
        )
        for index, (description, metadata) in enumerate((
            ("ALDI Kartenzahlung", {}),
            ("ALDI weekly groceries", {}),
            ("Bon Preu", {}),
            ("Mensa South Campus", {}),
            ("Mensa South Campus second booking", {}),
            ("Mensa generic receipt", {}),
            ("FlixBus", {}),
            ("Amazon order", {}),
            ("Amazon purchase", {"item_title": "office chair"}),
            ("Rossmann Kartenzahlung", {}),
            ("Rossmann Filiale", {}),
            ("dm drogerie", {}),
            ("dm drogerie Filiale", {}),
            ("Budni", {}),
            ("Supermercado Esclat", {}),
            ("Esclat Hipermercat", {}),
            ("Abonnement fibre optique", {}),
            ("Reparación de calzado", {}),
            ("Amazon order, no item title", {}),
            ("Prime subscription", {"item_title": "Amazon Prime subscription"}),
            ("Amazon order with mixed purposes", {"item_title": "Bookcase and dental cleaning"}),
            ("Glasfasergebühr Januar", {}),
            ("Studiengebühr Wintersemester", {}),
            ("Kontoführungsentgelt", {}),
            ("KiK Kartenzahlung", {}),
            ("KiK Filiale", {}),
            ("Woolworth Haushaltswaren", {}),
            ("Woolworth Filiale", {}),
            ("Wohnungskaution", {}),
            ("Jack & Jones", {}),
            ("MAWISTA Versicherungsschein", {}),
            ("Privathaftpflichtversicherung", {}),
        ), start=1)
    ]
    with Session(engine) as db:
        parsed = ParsedImport("revolut", Institution.REVOLUT, transactions)
        preview = create_preview(db, [("revolut.csv", "test-sha", parsed)])
        result = confirm_batch(db, preview["batch_id"])
        db.flush()
        stored = {tx.original_description: tx for tx in db.scalars(select(Transaction))}
        assert result["imported"] == len(transactions)
        assert stored["ALDI Kartenzahlung"].category.name == "ALDI"
        assert stored["ALDI Kartenzahlung"].category.parent.name == "Supermarkets"
        assert stored["Bon Preu"].category.name == "Supermarkets"
        assert stored["Mensa South Campus"].category.name == "South campus"
        assert stored["Mensa South Campus"].classification_source == "local_student_detail"
        assert stored["FlixBus"].category.name == "Intercity travel"
        assert stored["Amazon order"].category is None
        assert stored["Amazon order"].needs_review
        assert stored["Amazon purchase"].category.name == "Household goods"
        assert stored["Rossmann Filiale"].category.name == "Rossmann"
        assert stored["dm drogerie Filiale"].category.name == "dm"
        assert stored["dm drogerie Filiale"].category.parent.name == "Drugstores"
        assert stored["Budni"].category.name == "Drugstores"
        assert stored["Supermercado Esclat"].category.name == "Esclat"
        assert stored["Esclat Hipermercat"].category.parent.name == "Supermarkets"
        assert stored["Abonnement fibre optique"].category.name == "Internet plans"
        assert stored["Reparación de calzado"].category.name == "Shoe repairs"
        assert stored["Amazon order, no item title"].category is None
        assert stored["Prime subscription"].category.name == "Digital subscriptions"
        assert stored["Amazon order with mixed purposes"].category is None
        assert stored["Glasfasergebühr Januar"].category.name == "Internet plans"
        assert stored["Glasfasergebühr Januar"].transaction_type == TransactionType.EXPENSE
        assert stored["Studiengebühr Wintersemester"].category.name == "Tuition and semester fees"
        assert stored["Kontoführungsentgelt"].category.name == "Bank fees"
        assert stored["Kontoführungsentgelt"].transaction_type == TransactionType.FEE
        assert stored["KiK Filiale"].category.name == "KiK"
        assert stored["KiK Filiale"].classification_source == "local_preference"
        assert "bank_evidence_path" not in stored["KiK Filiale"].classification_evidence
        assert stored["Woolworth Haushaltswaren"].classification_source == "local_explicit_evidence"
        assert stored["KiK Filiale"].category.parent_id == stored["Woolworth Filiale"].category.parent_id
        assert stored["KiK Filiale"].category.parent.name == "Household goods"
        assert stored["Wohnungskaution"].category.name == RENTAL_DEPOSIT
        assert stored["Wohnungskaution"].category.parent.name == "Expenses"
        assert stored["Jack & Jones"].category.name == "Clothing stores"
        assert stored["MAWISTA Versicherungsschein"].category.name == "Health insurance"
        assert stored["MAWISTA Versicherungsschein"].category.parent.name == HEALTH
        assert stored["Privathaftpflichtversicherung"].category.name == "Insurance"

        first_booking = next(record for record in transactions if record.description == "Bon Preu")
        repeated = replace(first_booking, source_uid="next-bon-preu", posting_date=date(2026, 11, 20))
        next_upload = ParsedImport("revolut", Institution.REVOLUT, [repeated])
        next_preview = create_preview(db, [("later.csv", "second-test-sha", next_upload)])
        confirm_batch(db, next_preview["batch_id"])
        db.flush()
        bookings = db.scalars(select(Transaction).where(Transaction.original_description == "Bon Preu")).all()
        assert len(bookings) == 2
        assert {tx.category.name for tx in bookings} == {"Bon Preu"}


def test_sparkasse_card_acceptor_identifies_ca_without_matching_generic_ca(monkeypatch, tmp_path):
    rules = tmp_path / "example.json"
    rules.write_text('{"aliases":{"0000 ca exampletown":"C&A"}}')
    monkeypatch.setattr(get_settings(), "private_rules_path", rules)
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    monkeypatch.setattr(spending_classifier, "_student_details", lambda db, rows: {})
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    card = NormalizedTransaction(
        institution=Institution.SPARKASSE, format_key="camt", account_external_id="account",
        account_name="Checking", source_uid="ca-branch", posting_date=date(2026, 10, 14),
        amount=Decimal("-20"), currency="EUR", description="Debitk.10 · DIGITALE KARTE (ANDROID)",
        status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
        counterparty="0000 CA EXAMPLETOWN",
        ultimate_creditor="0000 CA EXAMPLETOWN/Example Street/Exampletown/DE",
    )
    named = replace(card, source_uid="brand", posting_date=date(2026, 11, 6), counterparty=None,
                    ultimate_creditor=None, description="C&A")
    ambiguous = replace(card, source_uid="ambiguous-ca", posting_date=date(2026, 11, 7),
                        counterparty="CA EXAMPLETOWN", ultimate_creditor=None)
    with Session(engine) as db:
        batch = create_preview(db, [("bank.xml", "ca-check", ParsedImport("camt", Institution.SPARKASSE, [card, named, ambiguous]))])
        confirm_batch(db, batch["batch_id"])
        rows = {tx.posting_date: tx for tx in db.scalars(select(Transaction))}
        branch, brand, other = (rows[record.posting_date] for record in (card, named, ambiguous))
        assert branch.merchant_id == brand.merchant_id
        assert branch.merchant.display_name == "C&A"
        assert branch.category.name == "Clothing stores"
        assert branch.category.parent.name == CLOTHING
        assert branch.ultimate_creditor == card.ultimate_creditor
        assert other.category is None and other.needs_review


def test_travel_education_and_sport_use_statement_purpose():
    def path(description, creditor=None, counterparty=None):
        return purchase_path(Transaction(
            original_description=description,
            ultimate_creditor=creditor,
            counterparty=counterparty,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-20"),
        ))

    assert path("Wintersemester 2026/27 incl. Deutschlandticket", creditor="Universität Beispielstadt") == [
        "Expenses", EDUCATION, "Tuition and semester fees",
    ]
    assert path("Deutschlandticket") == ["Expenses", TRANSPORT, "Local public transport"]
    assert path("Card payment", creditor="METRO TRANSIT/CENTRE/ES/1") == [
        "Expenses", TRAVEL, "Transport at destination", "Metro",
    ]
    assert path("Card payment", creditor="OVPAY/NL/1") == ["Expenses", TRAVEL, "Transport at destination"]
    assert path("Booking.com") == ["Expenses", TRAVEL, "Travel Booking Platforms"]
    assert path("Card payment", creditor="FlixBus", counterparty="Klarna Bank") == [
        "Expenses", TRAVEL, "Intercity travel",
    ]
    assert path("Klarna Bank") is None
    assert path("Bulk.com") == ["Expenses", FITNESS, "Sports Nutrition"]
    assert path("Apotheke") == ["Expenses", HEALTH, "Pharmacy"]


def test_model_requires_venue_evidence_for_named_dining_subcategories():
    anchor = ["Expenses", DINING, "University Dining"]
    proposal = [*anchor, "South campus"]
    assert not supports_detail(Transaction(original_description="Mensa Neuer Campus"), anchor, proposal)
    assert not supports_detail(Transaction(original_description="Mensa Southern Hall"), anchor, proposal)
    assert supports_detail(Transaction(original_description="Mensa South Campus"), anchor, proposal)
    assert not supports_detail(Transaction(original_description="Mensa South Campus / Mensa North Campus"), anchor, proposal)


def test_platforms_require_purchase_evidence_and_keep_conflicting_travel_types_broad():
    def path(description, counterparty=None, **metadata):
        return purchase_path(Transaction(
            original_description=description,
            counterparty=counterparty,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-20"),
            raw_metadata=metadata,
        ))

    intercity = ["Expenses", TRAVEL, "Intercity travel"]
    reference = "XA123456789012345678901234"
    checksum = "abcdef0123" * 5
    remittance = [f"{reference}, FlixBus, {checksum}, reference, order"]
    assert path("Amazon Flight") is None
    assert path("Amazon Hotel") is None
    assert path("Amazon order", item_title="office chair") == ["Expenses", HOME, "Household goods"]
    assert path("eDreams hotel and flight") == ["Expenses", TRAVEL, "Travel Booking Platforms"]
    assert path("Booking.com hotel") == ["Expenses", TRAVEL, "Accommodation"]
    assert path("Deutschlandticket", "DB Vertrieb") == ["Expenses", TRANSPORT, "Local public transport"]
    assert path("ICE Fahrkarte", "DB Vertrieb") == intercity
    assert path("Online transfer", "Klarna Bank", remittance_information=remittance) == intercity
    assert path("Klarna - a note about FlixBus", "Klarna Bank") is None
    assert path("Online transfer", "Klarna Bank", remittance_information=[
        f"{reference}, Temu.com, {checksum}, reference, order",
    ]) is None
    assert path("Online transfer", "Klarna Bank", remittance_information=[
        f"{reference}, bulk.comde DATUM 01.01.2025, 09.00 UHR",
    ]) == ["Expenses", FITNESS, "Sports Nutrition"]
    assert path("Amazon Prime remote control", "Amazon") is None
    assert path(f"{reference}, Steam, {checksum}, reference, order", "Klarna Bank") == [
        "Expenses", LEISURE, "Video games",
    ]
    assert path(f"{reference}, Steam, {'0' * 18}, {'1' * 16} DATUM 02.01.2025, 10.00 UHR", "Klarna Bank") == [
        "Expenses", LEISURE, "Video games",
    ]
    assert path("steam cleaner", "Amazon") is None


@pytest.mark.parametrize(("description", "creditor", "expected"), [
    ("Airbnb", None, [TRAVEL, "Travel Booking Platforms"]),
    ("Card payment", "Example Waschsalon/Example Street/Exampletown/DE", [HOME, "Laundry"]),
    ("Card payment", "Example district/Exampletown/DE", None),
    ("Card payment", "HOFBRÄU WIRTSHAUS//EXAMPLETOWN/DE", [DINING, "Restaurants"]),
    ("Card payment", "Example Burger Restaurant//Exampletown/DE", [DINING, "Fast Food", "Burgers"]),
    ("BLUME 2000 Exampletown", None, [HOME, "Flowers and plants"]),
    ("Card payment", "Example Supermercado/Example Street/Exampletown/DE/0", [GROCERIES, "Supermarkets"]),
    ("Flaconi", None, [CARE, "Beauty and fragrance"]),
    ("BSTN Store", None, [CLOTHING, "Clothing stores", "BSTN"]),
])
def test_distinct_merchant_evidence_uses_the_right_purchase_category(description, creditor, expected):
    row = Transaction(
        original_description=description, ultimate_creditor=creditor,
        transaction_type=TransactionType.EXPENSE, amount=Decimal("-20"),
    )
    assert purchase_path(row) == (["Expenses", *expected] if expected else None)


def test_housing_rent_distinguishes_vehicle_rentals_and_deposits():
    def path(description):
        return purchase_path(Transaction(
            original_description=description,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-80"),
        ))

    assert path("Nettokaltmiete November") == ["Expenses", RENT]
    assert path("Wohnungsmiete Dezember") == ["Expenses", RENT]
    assert path("Rent a car") == ["Expenses", TRAVEL, "Car rental"]
    assert path("Rent a bike") == ["Expenses", TRANSPORT, "Bike rental"]
    assert path("Kaution für Wohnung") == ["Expenses", RENTAL_DEPOSIT]
    assert path("Car rental deposit") == ["Expenses", TRAVEL, "Car rental"]
    assert path("Amazon order rent reference") is None


def test_confirmed_purchase_evidence_is_tied_to_the_occurrence_or_the_rent_pattern():
    amount = Decimal("-700")
    keys = {("bank", "landlord", "EUR", amount)}
    tx = Transaction(
        id="linked", account_id="bank", merchant_id="landlord", currency="EUR", amount=amount,
        original_description="August 2026 DATUM 01.08.2026", transaction_type=TransactionType.EXPENSE,
    )
    assert spending_classifier._purchase_evidence(tx, {}, keys) == (["Expenses", RENT], "rent_history")
    tx.original_description = "Kaution März 2026"
    assert spending_classifier._purchase_evidence(tx, {}, keys) == (
        ["Expenses", RENTAL_DEPOSIT], "rent_history",
    )
    tx.merchant_id = "other"
    assert spending_classifier._purchase_evidence(tx, {}, keys)[0] is None
    tx.original_description = "Amazon order"
    assert spending_classifier._purchase_evidence(tx, {"linked": {"Amazon · Computer Monitor"}}, keys) == (
        ["Expenses", ELECTRONICS, "Computer equipment"], "confirmed_payment",
    )
    assert spending_classifier._purchase_evidence(tx, {"other": {"Amazon · Computer Monitor"}}, keys)[0] is None
    tx.counterparty = "Klarna"
    tx.raw_metadata = {"remittance_information": ["Purchase at ABOUT YOU | REFERENCE"]}
    assert purchase_path(tx) == ["Expenses", CLOTHING, "Clothing stores", "About You"]


def test_generic_processor_note_preserves_independent_merchant_evidence():
    def path(description, counterparty=None, creditor=None):
        return purchase_path(Transaction(
            original_description=description,
            counterparty=counterparty,
            ultimate_creditor=creditor,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-20"),
        ))

    assert path("PayPal payment, order 3915", "FlixBus") == ["Expenses", TRAVEL, "Intercity travel"]
    assert path("Zahlung über Klarna", "EDEKA") == ["Expenses", GROCERIES, "Supermarkets", "EDEKA"]
    assert path("Payment routed by PayPal", "Temu") is None
    assert path("Klarna payment reference 123", "Unknown payee") is None
    assert path("PayPal payment, order 3915") is None
    assert path("PayPal payment, order 3915", "FlixBus", "Amazon") is None
    assert path("PayPal payment for a bike rental", "FlixBus") is None


def test_two_recognized_retailers_keep_the_shared_category():
    def path(description):
        return purchase_path(Transaction(
            original_description=description,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-20"),
        ))

    assert path("ALDI and LIDL") == ["Expenses", GROCERIES, "Supermarkets"]
    assert path("Rossmann and dm drogerie") == ["Expenses", CARE, "Drugstores"]


def test_camt_spending_codes_are_used_only_when_they_support_a_debit():
    def path(description, code, indicator="DBIT"):
        return purchase_path(Transaction(
            original_description=description,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-80"),
            raw_metadata={"purpose_code": code, "credit_debit_indicator": indicator},
        ))

    assert path("Direct debit", "ELEC") == ["Expenses", HOME, "Electricity"]
    assert path("Unspecified payment", "EDUC") == ["Expenses", EDUCATION, "Tuition and semester fees"]
    assert path("Invoice", "PHON") == ["Expenses", DIGITAL, "Telephone bills"]
    assert path("Invoice", "IDCP") is None
    assert path("Invoice", "TELI") is None
    assert path("Invoice", "ELEC", "CRDT") is None
    assert path("ALDI", "EDUC") is None
    assert path("Google One", "PHON") == ["Expenses", DIGITAL]


def test_card_addresses_do_not_supply_purchase_or_campus_evidence():
    def transaction(acceptor):
        return Transaction(
            original_description="Card payment",
            ultimate_creditor=acceptor,
            transaction_type=TransactionType.EXPENSE,
            amount=Decimal("-5"),
        )

    assert purchase_path(transaction("Example Shop/Hotelstr. 14/Hotel/DE/1")) is None
    assert purchase_path(transaction("Example Shop/REWE 2/Exampletown/DE/1")) is None
    assert purchase_path(transaction("LIDL/Hotelstr. 14/Hotel/DE/1")) == [
        "Expenses", GROCERIES, "Supermarkets", "LIDL",
    ]
    assert purchase_path(transaction("NLOV123456789/TERM/WWW.OVPAY.NL/NL/1")) == [
        "Expenses", TRAVEL, "Transport at destination",
    ]
    tx = transaction("Mensa Example/North campus/Exampletown/DE/1")
    anchor = ["Expenses", DINING, "University Dining"]
    assert purchase_path(tx) == anchor
    assert not supports_detail(tx, anchor, [*anchor, "North campus"])


def test_classification_counts_missing_and_legacy_allocations_separately(monkeypatch):
    monkeypatch.setattr(spending_classifier, "_student_details", lambda *args, **kwargs: {})
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    records = [
        NormalizedTransaction(
            institution=Institution.REVOLUT, format_key="revolut", account_external_id="account",
            account_name="Checking", source_uid=str(index), posting_date=date(2026, 11, index),
            amount=Decimal("-20"), currency="EUR", description=f"Unknown purchase {index}",
            status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
        )
        for index in range(1, 6)
    ]
    with Session(engine) as db:
        parsed = ParsedImport("revolut", Institution.REVOLUT, records)
        preview = create_preview(db, [("revolut.csv", "test-sha", parsed)])
        confirm_batch(db, preview["batch_id"])
        rows = list(db.scalars(select(Transaction).order_by(Transaction.posting_date)))
        leisure = ensure_category_path(db, ["Expenses", LEISURE])
        old = ensure_category_path(db, ["Entertainment & Recreation", "Entertainment"])
        conflicting = Category(name="Insufficient legacy evidence")
        db.add(conflicting)
        db.flush()
        plan = MonthlyPlan(month=date(2026, 11, 1), living_category_ids=[old.parent_id])
        db.add(plan)
        rows[1].category = conflicting
        rows[1].classification_source = "merchant_history"
        rows[1].needs_review = False
        for review in rows[1].reviews:
            review.status = ReviewStatus.RESOLVED
        rows[2].tags = ["fully_refunded"]
        rows[3].category = conflicting
        rows[3].splits = [TransactionSplit(category=leisure, amount=Decimal("20"))]
        rows[4].category = old
        rows[4].classification_source = "manual"
        db.flush()

        before = spending_classifier.classify_existing_spending(db)
        assert before["unclassified"] == 1
        assert before["legacy_categories"] == 2
        assert rows[1].needs_review
        assert rows[1].category == conflicting
        rebuild_spending_taxonomy(db)
        after = spending_classifier.classify_existing_spending(db)
        assert after["unclassified"] == 2
        assert after["legacy_categories"] == 0
        assert rows[4].category.name == LEISURE
        assert rows[4].classification_source == "manual"
        assert plan.living_category_ids == [rows[4].category_id]
        assert spending_classifier.spending_review_members(db) == {
            spending_classifier.SpendingReviewGroup.MISSING_DETAILS: {rows[0].id, rows[1].id},
        }



def test_merchant_history_preserves_manual_clearing_and_non_spending_rows(monkeypatch):
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    monkeypatch.setattr(spending_classifier, "_student_details", lambda *args, **kwargs: {})
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    sample = NormalizedTransaction(
        institution=Institution.REVOLUT, format_key="revolut", account_external_id="account",
        account_name="Checking", source_uid="1", posting_date=date(2026, 11, 1),
        amount=Decimal("-5"), currency="EUR", description="ALDI", counterparty="ALDI",
        status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
    )
    records = [
        sample,
        replace(sample, source_uid="2", posting_date=date(2026, 11, 2)),
        replace(sample, source_uid="3", posting_date=date(2026, 11, 3),
                amount=Decimal("5"), transaction_type=TransactionType.INCOME),
        replace(sample, source_uid="4", posting_date=date(2026, 11, 4), status=TransactionStatus.PENDING),
        replace(sample, source_uid="5", posting_date=date(2026, 11, 5)),
    ]
    with Session(engine) as db:
        preview = create_preview(db, [("sample.csv", "test-sha", ParsedImport("revolut", Institution.REVOLUT, records))])
        confirm_batch(db, preview["batch_id"])
        eligible, cleared, income, pending, refunded = db.scalars(select(Transaction).order_by(Transaction.posting_date)).all()
        cleared.category = None
        cleared.classification_source = "unclassified"
        cleared.classification_evidence = {"manual": True}
        refunded.tags = ["fully_refunded"]
        db.flush()
        spending_classifier.apply_bank_evidence(db)
        assert cleared.category is None

        unaffected = [cleared, income, pending, refunded]
        original_categories = [tx.category_id for tx in unaffected]
        target = ensure_category_path(db, ["Expenses", GROCERIES, "Supermarkets"])
        result = assign_merchant_category(
            eligible.merchant_id, MerchantCategoryAssignment(category_id=target.id, apply_to_history=True), db,
        )
        assert result["updated"] == 1
        assert eligible.category_id == target.id
        assert [tx.category_id for tx in unaffected] == original_categories


def test_merchant_holdout_preserves_training_examples_for_each_detail():
    from app.services.local_ml import _merchant_disjoint_holdout

    parent = ("Expenses", DINING, "University Dining")
    campus = (*parent, "Campus")
    labels = [parent, parent, campus, campus, campus, campus]
    merchants = ["both", "parent only", "both", "both", "both", "campus only"]
    held_out = _merchant_disjoint_holdout(labels, merchants, {parent, campus})

    assert held_out == {"parent only", "campus only"}
    assert {merchant for merchant in merchants if merchant not in held_out} == {"both"}


@pytest.mark.parametrize(("score", "source"), [(0.99, "local_student_detail"), (0.66, "local_explicit_evidence")])
def test_confirm_import_refines_prior_bookings_on_the_second_evidence_date(monkeypatch, score, source):
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    anchor = ["Expenses", DINING, "University Dining"]
    monkeypatch.setattr(spending_classifier, "_student_details", lambda db, rows: {
        row.id: ([*anchor, "North campus"], score) for row in rows
    })
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    record = NormalizedTransaction(
        institution=Institution.REVOLUT, format_key="revolut", account_external_id="account",
        account_name="Checking", source_uid="meal-1", posting_date=date(2026, 11, 4),
        amount=Decimal("-5"), currency="EUR", description="Mensa North Campus",
        status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
    )
    with Session(engine) as db:
        for index, row in enumerate((
            record,
            replace(record, source_uid="meal-2", posting_date=date(2026, 11, 8)),
            replace(record, source_uid="meal-3", posting_date=date(2026, 11, 12), description="Mensa general"),
        )):
            parsed = ParsedImport("revolut", Institution.REVOLUT, [row])
            preview = create_preview(db, [(f"sample-{index}.csv", f"hash-{index}", parsed)])
            confirm_batch(db, preview["batch_id"])
            db.flush()
            stored = list(db.scalars(select(Transaction)))
            assert len(stored) == index + 1
            assert {tx.category.name for tx in stored} == (
                {"University Dining"} if index < 2 else {"University Dining", "North campus"}
            )
            if index == 2:
                details = [tx for tx in stored if tx.category.name == "North campus"]
                assert len(details) == 2
                assert {tx.classification_source for tx in details} == {source}


@pytest.mark.parametrize("ambiguous", [False, True])
def test_each_confirmed_import_matches_installments_and_applies_their_category(monkeypatch, ambiguous):
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    original = NormalizedTransaction(
        institution=Institution.REVOLUT, format_key="revolut", account_external_id="account",
        account_name="Checking", source_uid="example", posting_date=date(2026, 10, 9),
        amount=Decimal("-14"), currency="EUR", description="Amazon",
        status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
    )
    with Session(engine, autoflush=False) as db:
        def import_records(records, key):
            parsed = ParsedImport("revolut", Institution.REVOLUT, records)
            preview = create_preview(db, [(f"{key}.csv", key, parsed)])
            return confirm_batch(db, preview["batch_id"])

        import_records([original, replace(original, source_uid="nov", posting_date=date(2026, 11, 9))], "prior")
        previous = list(db.scalars(select(Transaction)))
        payment = RecurringPayment(
            display_name="Amazon · Office chair", merchant_id=previous[0].merchant_id,
            expected_amount=Decimal("14"), confirmed=True, active=True, cadence_days=30,
            next_expected_date=date(2026, 12, 9),
            metadata_json={"schedule": "calendar_monthly", "kind": "installment", "remaining_installments": 2,
                           "matched_transactions": {tx.posting_date.isoformat(): tx.id for tx in previous}},
        )
        db.add(payment)
        db.flush()
        december = replace(original, source_uid="dec", posting_date=date(2026, 12, 9), amount=Decimal("-13.99"))
        records = [december]
        if ambiguous:
            records.append(replace(december, source_uid="ambiguous", amount=Decimal("-14")))
        import_records(records, "current")
        row = db.scalar(select(Transaction).where(Transaction.source_uid == "dec"))
        assert row is not None
        report = month_report(db, date(2026, 12, 1), date(2026, 12, 10), private=True)
        if ambiguous:
            assert row.category is None
            assert "2026-12-09" not in payment.metadata_json["matched_transactions"]
        else:
            assert row.category and row.category.name == "Household goods"
            assert row.classification_evidence["evidence_source"] == "confirmed_payment"
            assert payment.metadata_json["matched_transactions"]["2026-12-09"] == row.id
            assert [item["amount"] for item in report["forecast"]["matched"]] == ["13.9900"]
            assert report["forecast"]["due"] == []
            db.add(Category(name="Uncategorized"))
            db.flush()
            enforce_multi_category_safety(db)
            assert row.category and row.category.name == "Household goods"

            january = replace(december, source_uid="jan", posting_date=date(2027, 1, 10))
            assert import_records([january], "next-month")["imported"] == 1
            next_row = db.scalar(select(Transaction).where(Transaction.source_uid == "jan"))
            assert next_row and next_row.category and next_row.category.name == "Household goods"
            assert payment.metadata_json["matched_transactions"]["2027-01-09"] == next_row.id
            assert import_records([january], "overlapping-export")["imported"] == 0

            february = replace(december, source_uid="feb", posting_date=date(2027, 2, 9))
            import_records([february], "after-final-installment")
            later = db.scalar(select(Transaction).where(Transaction.source_uid == "feb"))
            assert later and later.category is None
            assert "2027-02-09" not in payment.metadata_json["matched_transactions"]


def test_import_uses_the_completed_detail_checkpoint(monkeypatch, tmp_path):
    from app.services import local_ml

    settings = get_settings()
    monkeypatch.setattr(settings, "model_directory", tmp_path)
    checkpoint_dir = tmp_path / "student"
    checkpoint_dir.mkdir()
    tx = Transaction(id="example")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        for day, kind, status, trained in (
            (1, "spending_details", "completed", True),
            (2, "spending_details", "evaluation_only", True),
            (3, "legacy", "completed", True),
            (4, "spending_details", "completed", False),
        ):
            run = MLModelRun(
                embedding_model=settings.embedding_model,
                config_json={"kind": kind},
                metrics_json={"student": {"trained": trained}},
                status=status,
                created_at=datetime(2026, 11, day, tzinfo=UTC),
            )
            db.add(run)
            db.flush()
            path = checkpoint_dir / f"{run.id}.pt"
            path.touch()
            if day == 1:
                eligible_checkpoint = path

        def verify_checkpoint(checkpoint, transactions, merchant_counts):
            assert checkpoint == eligible_checkpoint
            assert transactions == [tx]
            return [([], 0.0)]

        monkeypatch.setattr(local_ml, "predict_import_details", verify_checkpoint)
        assert spending_classifier._student_details(db, [tx], required=True) == {"example": ([], 0.0)}


def test_local_learning_on_new_import_and_button(monkeypatch, tmp_path):
    from app.api import classify_with_local_model

    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    monkeypatch.setattr(get_settings(), "private_rules_path", tmp_path / "none.json")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as db:
        def add(day, amount="-6.25", account="checking"):
            record = NormalizedTransaction(
                institution=Institution.REVOLUT, format_key="revolut", account_external_id=account,
                account_name=account, source_uid=str(day), posting_date=date(2025, 1, day),
                amount=Decimal(amount), currency="EUR", description="Orchid Terminal",
                status=TransactionStatus.BOOKED, transaction_type=TransactionType.EXPENSE,
            )
            parsed = ParsedImport("revolut", Institution.REVOLUT, [record])
            preview = create_preview(db, [("sample.csv", str(day), parsed)])
            confirm_batch(db, preview["batch_id"])
            return db.scalar(select(Transaction).where(Transaction.posting_date == record.posting_date))

        first = add(1)
        category = ensure_category_path(db, ["Expenses", HOME, "Laundry"])
        first.category, first.classification_source = category, "manual"
        db.commit()
        second = add(2)
        assert not second.category_id
        second.category, second.classification_source = category, "manual"
        db.commit()
        third = add(3)
        assert third.classification_source == "local_correction"
        assert third.category_id == category.id
        fourth = add(4, "-8.50")
        assert not fourth.category_id
        assert not add(5, account="wallet").category_id
        assert classify_with_local_model(db)["learned"] == 1
        fourth.category, fourth.classification_source = category, "manual"
        db.commit()
        within = add(6, "-7.25")
        assert within.classification_evidence["match"] == "range"
        assert within.category_id == category.id
        assert not add(7, "-12.00").category_id
        assert not add(8, "-7.25", account="wallet").category_id
        assert classify_with_local_model(db)["learned"] == 2
        second.category = ensure_category_path(db, ["Expenses", DINING])
        db.commit()
        classify_with_local_model(db)
        assert first.category_id == category.id and second.category.name == DINING
        assert third.needs_review and not third.category_id
        assert within.needs_review and not within.category_id
        assert any(r.status == ReviewStatus.OPEN for r in third.reviews)


def test_housing_default_review_and_manual_protection(monkeypatch):
    from fastapi import HTTPException
    from app.api import CategoryDecision, classify_with_local_model, decide_category
    from app.services.category_review import category_reviews
    monkeypatch.setattr(get_settings(), "classification_mode", "local_ml")
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine, autoflush=False) as db:
        def add(day, description):
            item = NormalizedTransaction(
                institution=Institution.REVOLUT, format_key="revolut", account_external_id="account",
                account_name="Checking", source_uid=str(day), posting_date=date(2025, 2, day),
                counterparty="Orchid Properties", description=description,
                amount=Decimal("-80"), currency="EUR", status=TransactionStatus.BOOKED,
                transaction_type=TransactionType.EXPENSE,
            )
            parsed = ParsedImport("revolut", Institution.REVOLUT, [item])
            preview = create_preview(db, [("sample.csv", str(day), parsed)])
            confirm_batch(db, preview["batch_id"])
            return db.scalar(select(Transaction).where(Transaction.posting_date == item.posting_date))

        deposit = add(1, "Rental deposit")
        default = deposit.category
        deposit.merchant.default_category = default
        db.commit()
        rent = add(2, "Miete Februar")
        assert rent.merchant_id == deposit.merchant_id
        assert rent.category.name == RENT and deposit.category.name == RENTAL_DEPOSIT
        rent.category, rent.classification_source = default, "merchant_profile"
        db.commit()
        classify_with_local_model(db)
        assert rent.category.name == RENT
        rent.category, rent.classification_source = default, "manual"
        db.commit()
        classify_with_local_model(db)
        assert rent.category == default
        item = next(x for x in category_reviews(db) if x["id"] == rent.id)
        decision = CategoryDecision(current=item["current"], suggested=item["suggested"], apply=True)
        decide_category(rent.id, decision, db)
        assert rent.category.name == RENT and rent.classification_source == "manual"
        with pytest.raises(HTTPException) as stale:
            decide_category(rent.id, decision, db)
        assert stale.value.status_code == 409
        assert deposit.category == default
        rent.category, rent.classification_source = default, "merchant_profile"
        db.commit()
        decide_category(rent.id, decision.model_copy(update={"apply": False}), db)
        db.commit()
        classify_with_local_model(db)
        assert rent.category == default
        assert not any(x["id"] == rent.id for x in category_reviews(db))


def test_new_merchants_without_private_aliases(monkeypatch, tmp_path):
    monkeypatch.setattr(get_settings(), "private_rules_path", tmp_path / "absent")
    def classify(name, code=None):
        return purchase_path(Transaction(
            amount=Decimal("-5"), transaction_type=TransactionType.EXPENSE,
            ultimate_creditor=name, original_description=name, raw_metadata={"merchant_category_code": code},
        ))

    assert classify("7210 Orchid") is None
    for label in ("Ullrich Fil. 876//Example/DE", "HIT Supermarkt", "Globus Markthalle", "tegut", "Marktkauf"):
        assert classify(label)[1:3] == [GROCERIES, "Supermarkets"]
    for label in ("Ullrich GmbH", "Ullrich Fil. 876//Example/FR", "Hit Records", "Globus Baumarkt"):
        assert classify(label) is None
    assert classify("DANKE FAMILA//Example/DE")[1:3] == [GROCERIES, "Supermarkets"]
    assert classify("Garden Kebap")[1:3] == [DINING, "Fast Food"]
    assert classify("Pommes/Main Street/Testville/DEU")[1:3] == [DINING, "Fast Food"]
    assert classify("Pommes/Place/Testville/FR") is None
    assert classify("Orchid", "7210") == ["Expenses", HOME, "Laundry"]
    assert classify("Hotel Orchid", "5411") is None
    assert classify("KiK") is None and classify("Woolworth") is None
    assert classify("KiK clothing")[1] == CLOTHING
    assert classify("Woolworth kitchenware")[1] == HOME
    assert classify("817 CA TESTVILLE/Main Street/Testville/DE")[1] == CLOTHING
    assert classify("817 CA TESTVILLE/Main Street/Elsewhere/DE") is None
    assert classify("CA") is None
    monkeypatch.setattr(get_settings(), "home_country", "FR")
    assert classify("Metro Example/Main Street/Example/FR")[1] == TRANSPORT
    assert classify("Metro Example/Main Street/Example/IT")[1] == TRAVEL
