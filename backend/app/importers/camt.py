from __future__ import annotations

import hashlib
import io
import zipfile
from collections import Counter
from datetime import datetime, time
from decimal import Decimal
from xml.etree import ElementTree as ET

from ..models import Institution, TransactionStatus, TransactionType
from .base import NormalizedTransaction, ParsedImport


def _text(parent: ET.Element, path: str, ns: dict[str, str]) -> str | None:
    element = parent.find(path, ns)
    if element is None or element.text is None:
        return None
    value = element.text.strip()
    return value or None


def _all_text(parent: ET.Element, path: str, ns: dict[str, str]) -> list[str]:
    return [
        item.text.strip() for item in parent.findall(path, ns) if item.text and item.text.strip()
    ]


def _party_name(detail: ET.Element, party: str, ns: dict[str, str]) -> str | None:
    # CAMT producers use both the compact Cdtr/Nm form and the ISO 20022
    # PartyIdentification wrapper Cdtr/Pty/Nm. Sparkasse uses the latter.
    return _text(detail, f"n:RltdPties/n:{party}/n:Pty/n:Nm", ns) or _text(
        detail, f"n:RltdPties/n:{party}/n:Nm", ns
    )


def _kind(
    description: str, amount: Decimal, bank_code: str, purpose_code: str | None,
) -> tuple[TransactionType, bool]:
    if amount > 0 and purpose_code == "REFU":
        return TransactionType.REFUND, False
    text = f"{description} {bank_code}".casefold()
    if any(
        word in text for word in ("r\u00fcckerstattung", "erstattung", "refund", "r\u00fcckzahlung")
    ):
        return TransactionType.REFUND, False
    if "cashback" in text:
        return TransactionType.CASHBACK, False
    if any(word in text for word in ("eigen\u00fcbertrag", "own account", "paypal", "revolut")):
        return TransactionType.TRANSFER, True
    if amount < 0:
        return TransactionType.EXPENSE, False
    if amount > 0:
        return TransactionType.INCOME, False
    return TransactionType.ADJUSTMENT, True


def _parse_document(
    content: bytes, filename: str, seen: Counter[str]
) -> tuple[list[NormalizedTransaction], dict[str, object], list[dict[str, object]]]:
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError(f"Invalid CAMT XML in {filename}: {exc}") from exc
    if not root.tag.startswith("{urn:iso:std:iso:20022:tech:xsd:camt.052.001.08}"):
        raise ValueError(f"{filename} is not CAMT.052.001.08")
    namespace = root.tag.split("}", 1)[0][1:]
    ns = {"n": namespace}
    account_id = _text(root, ".//n:Rpt/n:Acct/n:Id/n:IBAN", ns) or _text(
        root, ".//n:Rpt/n:Acct/n:Id/n:Othr/n:Id", ns
    )
    if not account_id:
        raise ValueError(f"CAMT report {filename} has no account identifier")
    currency = _text(root, ".//n:Rpt/n:Acct/n:Ccy", ns) or "EUR"
    bank_name = _text(root, ".//n:Rpt/n:Acct/n:Svcr/n:FinInstnId/n:Nm", ns) or "Sparkasse"
    message_id = _text(root, ".//n:GrpHdr/n:MsgId", ns)

    balances: dict[str, dict[str, str]] = {}
    for balance in root.findall(".//n:Rpt/n:Bal", ns):
        code = _text(balance, "n:Tp/n:CdOrPrtry/n:Cd", ns) or "UNKNOWN"
        amount_element = balance.find("n:Amt", ns)
        amount = (
            Decimal(amount_element.text.strip()) if amount_element is not None else Decimal("0")
        )
        if _text(balance, "n:CdtDbtInd", ns) == "DBIT":
            amount = -amount
        balance_date = _text(balance, "n:Dt/n:Dt", ns) or _text(balance, "n:Dt/n:DtTm", ns)
        balances[code] = {
            "amount": format(amount, "f"),
            "currency": amount_element.attrib.get("Ccy", currency)
            if amount_element is not None
            else currency,
            "date": balance_date or "",
        }

    transactions: list[NormalizedTransaction] = []
    warnings: list[dict[str, object]] = []
    entries = root.findall(".//n:Rpt/n:Ntry", ns)
    for entry_index, entry in enumerate(entries):
        entry_amount_element = entry.find("n:Amt", ns)
        if entry_amount_element is None or entry_amount_element.text is None:
            warnings.append(
                {"code": "camt_missing_amount", "file": filename, "entry": entry_index + 1}
            )
            continue
        entry_amount = Decimal(entry_amount_element.text.strip())
        indicator = _text(entry, "n:CdtDbtInd", ns)
        if indicator not in {"CRDT", "DBIT"}:
            warnings.append(
                {
                    "code": "camt_invalid_credit_debit_indicator",
                    "file": filename,
                    "entry": entry_index + 1,
                    "message": "Entry was skipped because CdtDbtInd is missing or invalid",
                }
            )
            continue
        sign = Decimal("1") if indicator == "CRDT" else Decimal("-1")
        entry_status = _text(entry, "n:Sts/n:Cd", ns) or _text(entry, "n:Sts/n:Prtry", ns) or ""
        status = TransactionStatus.BOOKED if entry_status == "BOOK" else TransactionStatus.PENDING
        booking_date_text = _text(entry, "n:BookgDt/n:Dt", ns) or _text(
            entry, "n:BookgDt/n:DtTm", ns
        )
        if not booking_date_text:
            warnings.append(
                {"code": "camt_missing_booking_date", "file": filename, "entry": entry_index + 1}
            )
            continue
        booking_date = datetime.fromisoformat(booking_date_text).date()
        value_date = _text(entry, "n:ValDt/n:Dt", ns) or _text(entry, "n:ValDt/n:DtTm", ns)
        account_reference = _text(entry, "n:AcctSvcrRef", ns)
        tx_details = entry.findall("n:NtryDtls/n:TxDtls", ns) or [entry]

        for detail_index, detail in enumerate(tx_details):
            detail_amount_element = detail.find("n:Amt", ns)
            unsigned_amount = (
                Decimal(detail_amount_element.text.strip())
                if detail_amount_element is not None and detail_amount_element.text
                else entry_amount
            )
            amount = unsigned_amount * sign
            creditor = _party_name(detail, "Cdtr", ns)
            debtor = _party_name(detail, "Dbtr", ns)
            ultimate_creditor = _party_name(detail, "UltmtCdtr", ns)
            ultimate_debtor = _party_name(detail, "UltmtDbtr", ns)
            counterparty = creditor if indicator == "DBIT" else debtor
            ultimate_party = ultimate_creditor if indicator == "DBIT" else ultimate_debtor
            remittance = _all_text(detail, "n:RmtInf/n:Ustrd", ns)
            additional = _text(entry, "n:AddtlNtryInf", ns)
            description_parts = [*remittance]
            if additional and additional not in description_parts:
                description_parts.append(additional)
            description = (
                " \u00b7 ".join(description_parts)
                or ultimate_party
                or counterparty
                or "Bank transaction"
            )
            domain = _text(detail, "n:BkTxCd/n:Domn/n:Cd", ns) or ""
            family = _text(detail, "n:BkTxCd/n:Domn/n:Fmly/n:Cd", ns) or ""
            subfamily = _text(detail, "n:BkTxCd/n:Domn/n:Fmly/n:SubFmlyCd", ns) or ""
            proprietary = _text(detail, "n:BkTxCd/n:Prtry/n:Cd", ns) or ""
            bank_code = "/".join(part for part in (domain, family, subfamily, proprietary) if part)
            purpose_code = _text(detail, "n:Purp/n:Cd", ns)
            # Some banks include an explicit MCC in card or supplementary data.
            # Never interpret a bank transaction code or branch number as an MCC.
            codes = {
                (node.text or "").strip() for node in detail.iter()
                if node.tag.rsplit("}", 1)[-1] in {"MCC", "MrchntCtgyCd", "MerchantCategoryCode"}
                and (node.text or "").strip()
            }
            kind, needs_review = _kind(description, amount, bank_code, purpose_code)
            transaction_reference = (
                _text(detail, "n:Refs/n:TxId", ns)
                or _text(detail, "n:Refs/n:EndToEndId", ns)
                or _text(detail, "n:Refs/n:Prtry/n:Ref", ns)
            )
            base_uid = account_reference or transaction_reference
            if not base_uid:
                raw_identity = "|".join(
                    (
                        account_id,
                        booking_date.isoformat(),
                        format(amount, "f"),
                        currency,
                        description,
                        counterparty or "",
                        value_date or "",
                    )
                )
                base_uid = "fallback-" + hashlib.sha256(raw_identity.encode("utf-8")).hexdigest()
                needs_review = True
            if len(tx_details) > 1:
                base_uid = f"{base_uid}:{transaction_reference or detail_index}"
            occurrence = seen[base_uid]
            seen[base_uid] += 1
            source_uid = f"camt:{base_uid}" if occurrence == 0 else f"camt:{base_uid}:{occurrence}"
            if occurrence:
                warnings.append(
                    {
                        "code": "camt_duplicate_reference",
                        "file": filename,
                        "reference": base_uid,
                        "message": "A repeated CAMT reference was retained and flagged for review",
                    }
                )
                needs_review = True
            transactions.append(
                NormalizedTransaction(
                    institution=Institution.SPARKASSE,
                    format_key="sparkasse_camt052_v8",
                    account_external_id=account_id,
                    account_name=bank_name,
                    source_uid=source_uid,
                    posting_date=booking_date,
                    transaction_date=datetime.combine(booking_date, time.min),
                    amount=amount,
                    currency=(
                        detail_amount_element.attrib.get("Ccy", currency)
                        if detail_amount_element is not None
                        else entry_amount_element.attrib.get("Ccy", currency)
                    ),
                    description=description,
                    counterparty=counterparty,
                    ultimate_creditor=ultimate_party,
                    status=status,
                    transaction_type=kind,
                    needs_review=needs_review,
                    metadata={
                        "account_service_reference": account_reference,
                        "transaction_reference": transaction_reference,
                        "message_id": message_id,
                        "value_date": value_date,
                        "credit_debit_indicator": indicator,
                        "bank_transaction_code": bank_code,
                        "purpose_code": purpose_code,
                        "merchant_category_code": next(iter(codes)) if len(codes) == 1 else None,
                        "remittance_information": remittance,
                        "source_file": filename,
                    },
                )
            )

    if transactions and balances.get("CLBD"):
        transactions[-1].balance_after = Decimal(balances["CLBD"]["amount"])
    return transactions, {"file": filename, "balances": balances, "entries": len(entries)}, warnings


def parse_camt_zip(content: bytes) -> ParsedImport:
    seen: Counter[str] = Counter()
    transactions: list[NormalizedTransaction] = []
    reports: list[dict[str, object]] = []
    warnings: list[dict[str, object]] = []
    xml_file_count = 0
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            infos = archive.infolist()
            if len(infos) > 1000:
                raise ValueError("CAMT archive contains too many members")
            total_uncompressed = sum(info.file_size for info in infos if not info.is_dir())
            if total_uncompressed > 100 * 1024 * 1024:
                raise ValueError("CAMT archive expands beyond the 100 MB safety limit")
            for info in sorted(infos, key=lambda item: item.filename):
                if info.is_dir() or info.filename.startswith("__MACOSX/"):
                    continue
                if info.file_size > 10 * 1024 * 1024:
                    raise ValueError(f"CAMT member is unexpectedly large: {info.filename}")
                if info.compress_size and info.file_size / info.compress_size > 200:
                    raise ValueError(
                        f"CAMT member has an unsafe compression ratio: {info.filename}"
                    )
                member = archive.read(info)
                if not member.lstrip().startswith(b"<?xml") and b"<Document" not in member[:512]:
                    warnings.append(
                        {
                            "code": "zip_member_skipped",
                            "file": info.filename,
                            "message": "Not XML",
                        }
                    )
                    continue
                parsed, report, member_warnings = _parse_document(member, info.filename, seen)
                transactions.extend(parsed)
                reports.append(report)
                warnings.extend(member_warnings)
                xml_file_count += 1
    except zipfile.BadZipFile as exc:
        raise ValueError("Not a valid CAMT ZIP archive") from exc
    if xml_file_count == 0:
        raise ValueError("The ZIP archive contains no CAMT.052.001.08 XML reports")

    booked = [tx for tx in transactions if tx.is_finalized]
    debits = [tx for tx in booked if tx.amount < 0]
    credits = [tx for tx in booked if tx.amount > 0]
    return ParsedImport(
        format_key="sparkasse_camt052_v8",
        institution=Institution.SPARKASSE,
        transactions=transactions,
        warnings=warnings,
        reconciliation={
            "xml_file_count": xml_file_count,
            "record_count": len(transactions),
            "booked_count": len(booked),
            "debit_count": len(debits),
            "credit_count": len(credits),
            "total_debits": format(sum((tx.amount for tx in debits), Decimal("0")), "f"),
            "total_credits": format(sum((tx.amount for tx in credits), Decimal("0")), "f"),
            "account_ids": sorted({tx.account_external_id for tx in transactions}),
            "reports": reports,
        },
    )
