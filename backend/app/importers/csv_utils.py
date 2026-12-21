from __future__ import annotations

import csv
import io
from datetime import date, datetime
from decimal import Decimal, InvalidOperation


def decode_csv(content: bytes) -> tuple[str, str]:
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = content.decode(encoding)
            if "\x00" not in text:
                return text, encoding
        except UnicodeDecodeError:
            continue
    raise ValueError("The CSV encoding could not be detected")


def rows_from_csv(content: bytes, delimiter: str | None = None) -> tuple[list[dict[str, str]], str]:
    text, encoding = decode_csv(content)
    sample = text[:8192]
    if delimiter is None:
        try:
            delimiter = csv.Sniffer().sniff(sample, delimiters=",;\t").delimiter
        except csv.Error:
            delimiter = ","
    reader = csv.DictReader(io.StringIO(text), delimiter=delimiter)
    if not reader.fieldnames:
        raise ValueError("CSV header is missing")
    normalized = []
    for row in reader:
        normalized.append(
            {(key or "").strip(): (value or "").strip() for key, value in row.items()}
        )
    return normalized, encoding


def money(value: str | None, decimal_comma: bool = False) -> Decimal:
    if value is None or not value.strip():
        return Decimal("0")
    cleaned = value.strip().replace("\u00a0", "").replace("€", "")
    if decimal_comma or ("," in cleaned and "." not in cleaned):
        cleaned = cleaned.replace(".", "").replace(",", ".")
    else:
        cleaned = cleaned.replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid monetary value: {value!r}") from exc


def parse_datetime(value: str, formats: tuple[str, ...]) -> datetime:
    for fmt in formats:
        try:
            return datetime.strptime(value.strip(), fmt)
        except ValueError:
            pass
    try:
        return datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"Unsupported date/time value: {value!r}") from exc


def parse_date(value: str, formats: tuple[str, ...]) -> date:
    return parse_datetime(value, formats).date()
