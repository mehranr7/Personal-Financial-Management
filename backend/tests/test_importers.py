from __future__ import annotations

import io
import zipfile
from decimal import Decimal
from pathlib import Path

from app.importers import parse_file
from app.importers.sparkasse_csv import parse_sparkasse_category_csv
from app.models import TransactionStatus, TransactionType


def test_revolut_statuses_and_stable_identity(fixtures_dir: Path) -> None:
    content = (fixtures_dir / "revolut.csv").read_bytes()
    first = parse_file("weekly.csv", content)
    second = parse_file("overlap.csv", content)

    assert [item.status for item in first.transactions] == [
        TransactionStatus.BOOKED,
        TransactionStatus.PENDING,
        TransactionStatus.REVERTED,
    ]
    assert first.transactions[0].amount == Decimal("-20.00")
    assert [item.source_uid for item in first.transactions] == [
        item.source_uid for item in second.transactions
    ]
    assert first.reconciliation["finalized_count"] == 1


def test_paypal_day_first_dates_and_processing(fixtures_dir: Path) -> None:
    parsed = parse_file("paypal.csv", (fixtures_dir / "paypal.csv").read_bytes())

    assert len(parsed.transactions) == 2
    assert parsed.transactions[0].posting_date.isoformat() == "2026-11-09"
    assert parsed.transactions[0].fee_amount == Decimal("-0.01")
    assert parsed.transactions[0].metadata["net"] == "-10.00"
    assert parsed.transactions[1].status == TransactionStatus.PROCESSING
    assert parsed.transactions[1].transaction_type == TransactionType.TRANSFER


def test_extensionless_camt_zip_signs_and_preserves_remittance(fixtures_dir: Path) -> None:
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        output.writestr("statement-without-extension", (fixtures_dir / "camt.xml").read_bytes())

    parsed = parse_file("statement.zip", archive.getvalue())

    assert [item.amount for item in parsed.transactions] == [Decimal("-20.00"), Decimal("5.00")]
    assert parsed.transactions[0].metadata["remittance_information"] == [
        "Receipt line one",
        "Receipt line two",
    ]
    assert parsed.transactions[0].counterparty == "Sample Market"
    assert parsed.transactions[0].ultimate_creditor == "Sample Market Branch"
    assert len({item.source_uid for item in parsed.transactions}) == 2
    assert parsed.reconciliation["xml_file_count"] == 1


def test_windows_1252_category_csv_is_enrichment_only() -> None:
    content = (
        "Buchungstag;Betrag;Verwendungszweck;Kategorie\n"
        "11.11.2026;-20,00;Bäckerei Beispiel;Groceries\n"
    ).encode("windows-1252")

    parsed = parse_sparkasse_category_csv(content)

    assert parsed.transactions == []
    assert len(parsed.category_hints) == 1
    assert parsed.category_hints[0].amount == Decimal("-20.00")


def test_camt_refund_purpose_classifies_a_credit_without_refund_text(fixtures_dir: Path) -> None:
    content = (fixtures_dir / "camt.xml").read_bytes()
    content = content.replace(b">Refund<", b">Unspecified payment<")
    content = content.replace(b'<Amt Ccy="EUR">5.00</Amt><RmtInf>', b'<Amt Ccy="EUR">5.00</Amt>'
                              b'<Purp><Cd>REFU</Cd></Purp><RmtInf>')
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as output:
        output.writestr("statement.xml", content)

    debit, credit = parse_file("statement.zip", archive.getvalue()).transactions

    assert debit.transaction_type == TransactionType.EXPENSE
    assert credit.transaction_type == TransactionType.REFUND
    assert credit.metadata["purpose_code"] == "REFU"
    assert credit.amount == Decimal("5.00")
    assert credit.source_uid == "camt:ANON-REF-2"


def test_optional_merchant_category_codes(fixtures_dir):
    for filename, column in [("paypal.csv", "MCC"), ("revolut.csv", "Merchant Category Code")]:
        lines = (fixtures_dir / filename).read_bytes().splitlines()
        raw = lines[0] + b"," + column.encode() + b"\n" + lines[1] + b",7210\n"
        assert parse_file(filename, raw).transactions[0].metadata["merchant_category_code"] == "7210"
    xml = (fixtures_dir / "camt.xml").read_bytes()
    for codes, expected in [(b"<MCC>5411</MCC>", "5411"), (b"<MCC>5411</MCC><MCC>7210</MCC>", None)]:
        data = xml.replace(b"<TxDtls>", b"<TxDtls>" + codes, 1)
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w") as output:
            output.writestr("statement.xml", data)
        parsed = parse_file("statement.zip", archive.getvalue())
        assert parsed.transactions[0].metadata["merchant_category_code"] == expected
