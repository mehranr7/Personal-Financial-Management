from __future__ import annotations

import csv
import io

from .base import ParsedImport
from .camt import parse_camt_zip
from .csv_utils import decode_csv
from .paypal import REQUIRED as PAYPAL_REQUIRED
from .paypal import parse_paypal_csv
from .revolut import REQUIRED as REVOLUT_REQUIRED
from .revolut import parse_revolut_csv
from .sparkasse_csv import parse_sparkasse_category_csv


def parse_file(filename: str, content: bytes) -> ParsedImport:
    if content.startswith(b"PK\x03\x04"):
        return parse_camt_zip(content)
    text, _encoding = decode_csv(content)
    lines = text.splitlines()
    first_line = lines[0] if lines else ""
    delimiter = ";" if first_line.count(";") > first_line.count(",") else ","
    headers = {
        item.strip().lstrip("\ufeff")
        for item in next(csv.reader(io.StringIO(first_line), delimiter=delimiter), [])
    }
    if REVOLUT_REQUIRED.issubset(headers):
        return parse_revolut_csv(content)
    if PAYPAL_REQUIRED.issubset(headers):
        return parse_paypal_csv(content)
    if {header.casefold() for header in headers} & {"category", "kategorie"}:
        return parse_sparkasse_category_csv(content)
    raise ValueError(f"Unsupported import format: {filename}")
