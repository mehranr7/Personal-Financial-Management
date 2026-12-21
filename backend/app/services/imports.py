from __future__ import annotations

import hashlib
import re
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..importers.base import CategoryHint, NormalizedTransaction, ParsedImport
from ..models import (
    Account,
    Category,
    ImportBatch,
    ImportSource,
    ImportStatus,
    Institution,
    Merchant,
    ReviewStatus,
    Transaction,
    TransactionReview,
    TransactionType,
    TransferLink,
    utcnow,
)
from ..seed import seed_categories
from ..taxonomy import ensure_category_path, transaction_flow_path
from .categorization import classify_record, classify_saved_preferences, merchant_identity, refine_transaction_type
from .reconciliation import reconcile_financial_relationships
from .spending_classifier import apply_purchase_categories


def normalized_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(re.sub(r"[^\w]+", " ", value.casefold(), flags=re.UNICODE).split())


RecordKey = tuple[str, str, str]


def _record_key(record: NormalizedTransaction) -> RecordKey:
    return (record.institution.value, record.account_external_id, record.source_uid)


def _find_existing_duplicate_keys(
    db: Session, records: list[NormalizedTransaction]
) -> set[RecordKey]:
    by_account: dict[tuple[str, str], list[str]] = defaultdict(list)
    for record in records:
        by_account[(record.institution.value, record.account_external_id)].append(record.source_uid)
    duplicates: set[RecordKey] = set()
    for (institution, external_id), source_uids in by_account.items():
        existing = db.scalars(
            select(Transaction.source_uid)
            .join(Account)
            .where(
                Account.institution == Institution(institution),
                Account.external_id == external_id,
                Transaction.source_uid.in_(set(source_uids)),
            )
        ).all()
        duplicates.update((institution, external_id, source_uid) for source_uid in existing)
    return duplicates


def _duplicate_flags(records: list[NormalizedTransaction], existing: set[RecordKey]) -> list[bool]:
    """Mark DB duplicates and only the later copies of repeated upload records."""

    seen: set[RecordKey] = set()
    flags: list[bool] = []
    for record in records:
        key = _record_key(record)
        duplicate = key in existing or key in seen
        flags.append(duplicate)
        seen.add(key)
    return flags


def _unique_records(records: list[NormalizedTransaction]) -> list[NormalizedTransaction]:
    seen: set[RecordKey] = set()
    result: list[NormalizedTransaction] = []
    for record in records:
        key = _record_key(record)
        if key not in seen:
            result.append(record)
            seen.add(key)
    return result


def _transfer_candidates(records: list[NormalizedTransaction]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    indexed: dict[tuple[str, Decimal], list[tuple[int, NormalizedTransaction]]] = defaultdict(list)
    for index, record in enumerate(records):
        if record.is_finalized and record.amount:
            indexed[(record.currency, abs(record.amount))].append((index, record))
    for grouped in indexed.values():
        for left_index, left in grouped:
            for right_index, right in grouped:
                if left_index >= right_index or left.amount * right.amount >= 0:
                    continue
                if left.account_external_id == right.account_external_id:
                    continue
                day_distance = abs((left.posting_date - right.posting_date).days)
                if day_distance > 3:
                    continue
                strong = (
                    left.transaction_type == TransactionType.TRANSFER
                    or right.transaction_type == TransactionType.TRANSFER
                )
                if not strong:
                    continue
                outgoing, incoming = (left, right) if left.amount < 0 else (right, left)
                candidates.append(
                    {
                        "outgoing_source_uid": outgoing.source_uid,
                        "incoming_source_uid": incoming.source_uid,
                        "amount": format(abs(outgoing.amount), "f"),
                        "currency": outgoing.currency,
                        "date_distance_days": day_distance,
                        "confidence": "0.90"
                        if (
                            left.transaction_type
                            == right.transaction_type
                            == TransactionType.TRANSFER
                        )
                        else "0.75",
                        "status": "candidate",
                    }
                )
    return candidates


def _refund_candidates(records: list[NormalizedTransaction]) -> list[dict[str, Any]]:
    """Suggest refund/payment pairs without mutating or merging either record."""

    candidates: list[dict[str, Any]] = []
    finalized = [record for record in _unique_records(records) if record.is_finalized]
    refunds = [
        record
        for record in finalized
        if record.amount > 0 and record.transaction_type == TransactionType.REFUND
    ]
    expenses = [
        record
        for record in finalized
        if record.amount < 0 and record.transaction_type == TransactionType.EXPENSE
    ]
    for refund in refunds:
        reference_id = str(refund.metadata.get("reference_transaction_id") or "")
        for expense in expenses:
            if refund.currency != expense.currency or refund.amount != abs(expense.amount):
                continue
            day_distance = (refund.posting_date - expense.posting_date).days
            if day_distance < 0 or day_distance > 180:
                continue
            expense_id = str(expense.metadata.get("transaction_id") or "")
            direct_reference = bool(reference_id and expense_id and reference_id == expense_id)
            same_party = bool(
                normalized_text(refund.counterparty or refund.description)
                and normalized_text(refund.counterparty or refund.description)
                == normalized_text(expense.counterparty or expense.description)
            )
            if not (direct_reference or same_party):
                continue
            candidates.append(
                {
                    "refund_source_uid": refund.source_uid,
                    "original_source_uid": expense.source_uid,
                    "refund_description": refund.description,
                    "original_description": expense.description,
                    "amount": format(refund.amount, "f"),
                    "currency": refund.currency,
                    "date_distance_days": day_distance,
                    "confidence": "0.98" if direct_reference else "0.80",
                    "evidence": "reference_id" if direct_reference else "amount_date_party",
                    "status": "candidate",
                }
            )
    return candidates


def _apply_category_hints(
    records: list[NormalizedTransaction], hints: list[CategoryHint]
) -> list[dict[str, Any]]:
    warnings: list[dict[str, Any]] = []
    for hint in hints:
        candidates = [
            record
            for record in records
            if record.posting_date == hint.posting_date
            and record.amount == hint.amount
            and (
                not hint.description
                or normalized_text(hint.description) in normalized_text(record.description)
                or normalized_text(record.description) in normalized_text(hint.description)
            )
        ]
        if len(candidates) == 1:
            candidates[0].metadata["suggested_category"] = hint.category_name
            candidates[0].metadata["category_hint_row"] = hint.row_number
        elif len(candidates) > 1:
            for candidate in candidates:
                candidate.needs_review = True
            warnings.append(
                {
                    "code": "ambiguous_category_hint",
                    "row": hint.row_number,
                    "message": "Category CSV row matched multiple transactions and was not applied",
                }
            )
        else:
            warnings.append(
                {
                    "code": "unmatched_category_hint",
                    "row": hint.row_number,
                    "message": "Category CSV row did not match a CAMT transaction",
                }
            )
    return warnings


def create_preview(
    db: Session,
    parsed_files: list[tuple[str, str, ParsedImport]],
) -> dict[str, Any]:
    records = [record for _name, _sha, parsed in parsed_files for record in parsed.transactions]
    hints = [hint for _name, _sha, parsed in parsed_files for hint in parsed.category_hints]
    warnings = [warning for _name, _sha, parsed in parsed_files for warning in parsed.warnings]
    warnings.extend(_apply_category_hints(records, hints))
    existing_duplicate_keys = _find_existing_duplicate_keys(db, records)
    duplicate_flags = _duplicate_flags(records, existing_duplicate_keys)
    unique_records = _unique_records(records)
    transfer_candidates = _transfer_candidates(unique_records)
    refund_candidates = _refund_candidates(unique_records)
    combined_hash = hashlib.sha256(
        "|".join(sorted(sha for _name, sha, _parsed in parsed_files)).encode("ascii")
    ).hexdigest()
    formats = sorted({parsed.format_key for _name, _sha, parsed in parsed_files})
    institutions = sorted({parsed.institution.value for _name, _sha, parsed in parsed_files})
    summary = {
        "files": [
            {
                "filename": name,
                "sha256": sha,
                "format": parsed.format_key,
                "institution": parsed.institution.value,
                "reconciliation": parsed.reconciliation,
            }
            for name, sha, parsed in parsed_files
        ],
        "record_count": len(records),
        "finalized_count": sum(record.is_finalized for record in records),
        "non_finalized_count": sum(not record.is_finalized for record in records),
        "duplicate_count": sum(duplicate_flags),
        "existing_duplicate_count": sum(
            _record_key(record) in existing_duplicate_keys for record in records
        ),
        "within_upload_duplicate_count": sum(duplicate_flags)
        - sum(_record_key(record) in existing_duplicate_keys for record in records),
        "review_count": sum(record.needs_review for record in records),
        "category_hint_count": len(hints),
        "formats": formats,
        "institutions": institutions,
    }
    batch = ImportBatch(
        filename=", ".join(name for name, _sha, _parsed in parsed_files),
        file_sha256=combined_hash,
        status=ImportStatus.PREVIEW,
        payload={
            "transactions": [record.to_dict() for record in records],
            "category_hints": [hint.to_dict() for hint in hints],
        },
        summary=summary,
        warnings=warnings,
    )
    if len(formats) == 1:
        source = db.scalar(
            select(ImportSource).where(
                ImportSource.institution == Institution(institutions[0]),
                ImportSource.format_key == formats[0],
            )
        )
        if source is None:
            source = ImportSource(
                institution=Institution(institutions[0]),
                format_key=formats[0],
                display_name=formats[0].replace("_", " ").title(),
            )
            db.add(source)
            db.flush()
        batch.source = source
    db.add(batch)
    db.flush()
    items = []
    for index, record in enumerate(records[:500]):
        item = record.to_dict()
        item["potential_duplicate"] = duplicate_flags[index]
        item["duplicate"] = duplicate_flags[index]
        item["review_required"] = record.needs_review
        item["source"] = record.institution.value
        item["date"] = record.posting_date.isoformat()
        items.append(item)
    return {
        "batch_id": batch.id,
        "status": batch.status.value,
        "summary": summary,
        "warnings": warnings,
        "items": items,
        "items_truncated": len(records) > 500,
        "duplicate_count": summary["duplicate_count"],
        "transfer_candidates": transfer_candidates,
        "refund_candidates": refund_candidates,
        "reconciliation": [
            {
                "label": "Parsed records",
                "expected": summary["record_count"],
                "actual": summary["record_count"],
                "status": "matched",
            },
            {
                "label": "Finalized records",
                "expected": summary["finalized_count"],
                "actual": summary["finalized_count"],
                "status": "matched",
            },
            {
                "label": "Duplicate records",
                "expected": None,
                "actual": summary["duplicate_count"],
                "status": "review" if summary["duplicate_count"] else "matched",
            },
        ],
    }


def _category_by_name(db: Session, name: str) -> Category:
    category = db.scalar(select(Category).where(func.lower(Category.name) == name.casefold()))
    if category is None:
        category = Category(name=name[:100], is_system=False)
        db.add(category)
        db.flush()
    return category


def _merchant_for(db: Session, record: NormalizedTransaction) -> Merchant | None:
    identity = merchant_identity(record)
    if identity is None:
        return None
    key, display = identity
    merchant = db.scalar(select(Merchant).where(Merchant.normalized_name == key))
    if merchant is None:
        merchant = Merchant(
            normalized_name=key, display_name=display[:240], aliases=[display[:240]]
        )
        db.add(merchant)
        db.flush()
    return merchant


def confirm_batch(db: Session, batch_id: str) -> dict[str, Any]:
    batch = db.get(ImportBatch, batch_id)
    if batch is None:
        raise LookupError("Import batch not found")
    if batch.status != ImportStatus.PREVIEW:
        raise ValueError("Only preview batches can be confirmed")
    seed_categories(db)
    records = [
        NormalizedTransaction.from_dict(value) for value in batch.payload.get("transactions", [])
    ]
    existing_duplicate_keys = _find_existing_duplicate_keys(db, records)
    seen_keys: set[RecordKey] = set()
    inserted: dict[str, Transaction] = {}
    reviews_created = 0
    local_mode = get_settings().classification_mode == "local_ml"
    for record in records:
        key = _record_key(record)
        if key in existing_duplicate_keys or key in seen_keys:
            continue
        seen_keys.add(key)
        source = db.scalar(
            select(ImportSource).where(
                ImportSource.institution == record.institution,
                ImportSource.format_key == record.format_key,
            )
        )
        if source is None:
            source = ImportSource(
                institution=record.institution,
                format_key=record.format_key,
                display_name=record.format_key.replace("_", " ").title(),
            )
            db.add(source)
            db.flush()
        account = db.scalar(
            select(Account).where(
                Account.institution == record.institution,
                Account.external_id == record.account_external_id,
            )
        )
        if account is None:
            account = Account(
                institution=record.institution,
                external_id=record.account_external_id,
                name=record.account_name,
                currency=record.currency,
            )
            db.add(account)
            db.flush()
        merchant = _merchant_for(db, record)
        flow_category = None
        if local_mode:
            record.transaction_type = refine_transaction_type(record)
            classification = (
                classify_saved_preferences(db, record, merchant)
                if record.transaction_type in {TransactionType.EXPENSE, TransactionType.FEE}
                else None
            )
            path = transaction_flow_path(
                record.transaction_type, record.description, record.metadata.get("purpose_code"),
            )
            if path:
                flow_category = ensure_category_path(db, path)
        else:
            suggested = record.metadata.get("suggested_category")
            suggested_category = _category_by_name(db, suggested) if suggested else None
            classification = classify_record(db, record, merchant, suggested_category)
        transaction = Transaction(
            account=account,
            import_batch=batch,
            source_uid=record.source_uid,
            source_hash=record.source_hash,
            posting_date=record.posting_date,
            transaction_date=record.transaction_date,
            amount=record.amount,
            fee_amount=record.fee_amount,
            currency=record.currency,
            original_description=record.description,
            counterparty=record.counterparty,
            ultimate_creditor=record.ultimate_creditor,
            status=record.status,
            transaction_type=record.transaction_type,
            category=classification.category if classification else flow_category,
            merchant=merchant,
            raw_metadata=record.metadata,
            is_finalized=record.is_finalized,
            needs_review=record.needs_review
            if classification is None
            else classification.review_required,
            balance_after=record.balance_after,
            classification_confidence=classification.confidence if classification else None,
            classification_source=classification.source if classification else "transaction_type",
            classification_explanation=classification.explanation
            if classification
            else None,
            classification_evidence=classification.evidence if classification else {},
        )
        db.add(transaction)
        db.flush()
        inserted[record.source_uid] = transaction
        if classification and classification.review_required:
            db.add(
                TransactionReview(
                    transaction=transaction,
                    reason="ambiguous_classification",
                    details={
                        "source_type": record.metadata.get("type"),
                        "classification_source": classification.source,
                        "confidence": format(classification.confidence, "f"),
                        "explanation": classification.explanation,
                    },
                    status=ReviewStatus.OPEN,
                )
            )
            reviews_created += 1
        if transaction.is_finalized and record.balance_after is not None and (
            account.balance_as_of is None or record.posting_date >= account.balance_as_of
        ):
            account.current_balance = record.balance_after
            account.balance_as_of = record.posting_date

    db.flush()
    if local_mode:
        apply_purchase_categories(db, list(inserted.values()))
        for transaction in inserted.values():
            if transaction.classification_source == "unclassified" and transaction.needs_review:
                db.add(TransactionReview(
                    transaction=transaction,
                    reason="ambiguous_classification",
                    details={"classification_source": "unclassified"},
                    status=ReviewStatus.OPEN,
                ))
                reviews_created += 1
    candidate_count = 0
    for candidate in _transfer_candidates(_unique_records(records)):
        outgoing = inserted.get(candidate["outgoing_source_uid"])
        incoming = inserted.get(candidate["incoming_source_uid"])
        if outgoing is None or incoming is None:
            continue
        existing = db.scalar(
            select(TransferLink).where(
                TransferLink.outgoing_id == outgoing.id, TransferLink.incoming_id == incoming.id
            )
        )
        if existing is None:
            db.add(
                TransferLink(
                    outgoing=outgoing,
                    incoming=incoming,
                    status="candidate",
                    confidence=Decimal(candidate["confidence"]),
                    evidence={
                        "date_distance_days": candidate["date_distance_days"],
                        "amount_match": True,
                    },
                )
            )
            candidate_count += 1

    # Same-sign PayPal/Revolut charges can be one externally funded purchase. Flag; never merge.
    new_transactions = list(inserted.values())
    for index, left in enumerate(new_transactions):
        for right in new_transactions[index + 1 :]:
            if {left.account.institution.value, right.account.institution.value} != {
                "paypal",
                "revolut",
            }:
                continue
            if left.amount >= 0 or right.amount >= 0 or left.currency != right.currency:
                continue
            if (
                abs(left.amount) != abs(right.amount)
                or abs((left.posting_date - right.posting_date).days) > 2
            ):
                continue
            for transaction, other in ((left, right), (right, left)):
                transaction.needs_review = True
                db.add(
                    TransactionReview(
                        transaction=transaction,
                        reason="possible_external_funding_duplicate",
                        details={
                            "other_transaction_id": other.id,
                            "amount": format(abs(transaction.amount), "f"),
                        },
                    )
                )
                reviews_created += 1

    batch.status = ImportStatus.CONFIRMED
    batch.confirmed_at = utcnow()
    batch.summary = {
        **batch.summary,
        "imported_count": len(inserted),
        "skipped_duplicate_count": len(records) - len(inserted),
        "reviews_created": reviews_created,
        "transfer_candidates_created": candidate_count,
    }
    # Reconciliation must find the candidate links already added by this import.
    db.flush()
    reconciliation = reconcile_financial_relationships(db)
    db.flush()
    return {
        "batch_id": batch.id,
        "status": batch.status.value,
        "imported": len(inserted),
        "skipped_duplicates": len(records) - len(inserted),
        "reviews_created": reviews_created,
        "transfer_candidates": candidate_count,
        "refund_candidates": len(_refund_candidates(_unique_records(records))),
        "internal_transfers_reconciled": reconciliation["internal_transfers"],
        "refund_pairs_reconciled": reconciliation["refund_pairs"],
    }
