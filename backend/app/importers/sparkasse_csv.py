from __future__ import annotations

from decimal import Decimal

from ..models import Institution
from .base import CategoryHint, ParsedImport
from .csv_utils import money, parse_date, rows_from_csv


def _first(row: dict[str, str], names: tuple[str, ...]) -> str:
    casefolded = {key.casefold(): value for key, value in row.items()}
    for name in names:
        if name.casefold() in casefolded and casefolded[name.casefold()]:
            return casefolded[name.casefold()]
    return ""


def parse_sparkasse_category_csv(content: bytes) -> ParsedImport:
    rows, encoding = rows_from_csv(content, delimiter=";")
    if not rows or not any(key.casefold() in {"category", "kategorie"} for key in rows[0]):
        raise ValueError("Not a supported Sparkasse categorized CSV")
    hints: list[CategoryHint] = []
    warnings: list[dict[str, object]] = []
    for row_number, row in enumerate(rows, start=2):
        category = _first(row, ("Category", "Kategorie"))
        date_text = _first(row, ("Buchungstag", "Buchungsdatum", "Date", "Datum"))
        amount_text = _first(row, ("Betrag", "Amount", "Umsatz"))
        description = _first(
            row,
            (
                "Verwendungszweck",
                "Beschreibung",
                "Description",
                "Name Zahlungsbeteiligter",
                "Begünstigter/Zahlungspflichtiger",
            ),
        )
        if not category or not date_text or not amount_text:
            warnings.append(
                {
                    "code": "category_hint_incomplete",
                    "row": row_number,
                    "message": "Category enrichment row is missing category, date, or amount",
                }
            )
            continue
        amount = money(amount_text, decimal_comma=True)
        hints.append(
            CategoryHint(
                posting_date=parse_date(date_text, ("%d.%m.%Y", "%d/%m/%Y", "%Y-%m-%d")),
                amount=amount,
                description=description,
                category_name=category,
                row_number=row_number,
            )
        )
        if amount == Decimal("0"):
            warnings.append(
                {
                    "code": "zero_amount_category_hint",
                    "row": row_number,
                    "message": (
                        "Zero-amount enrichment row was preserved but cannot identify spending"
                    ),
                }
            )
    return ParsedImport(
        format_key="sparkasse_category_csv",
        institution=Institution.SPARKASSE,
        category_hints=hints,
        warnings=warnings,
        reconciliation={
            "record_count": len(rows),
            "usable_hint_count": len(hints),
            "zero_amount_count": sum(hint.amount == 0 for hint in hints),
            "encoding": encoding,
        },
    )
