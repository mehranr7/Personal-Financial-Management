from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..importers.base import NormalizedTransaction
from ..models import (
    Category,
    CategoryRule,
    Merchant,
    ReviewStatus,
    RuleMatchField,
    Transaction,
    TransactionReview,
    TransactionStatus,
    TransactionType,
)
from .purchase_evidence import has_bank_account_fee_evidence, is_ca_retailer

AUTO_APPLY_CONFIDENCE = Decimal("0.90")


def normalized_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(re.sub(r"[^\w]+", " ", value.casefold(), flags=re.UNICODE).split())


# Stable identities for common processors and merchants that frequently add branch,
# terminal, or reference data to statement descriptions. This affects identity only;
# category assignment is handled separately and remains evidence based.
_CANONICAL_MERCHANTS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(pattern, re.IGNORECASE), display)
    for pattern, display in (
        (r"\brewe\b", "Rewe"),
        (r"\bedeka\b", "Edeka"),
        (r"\blidl\b", "Lidl"),
        (r"\baldi\b", "Aldi"),
        (r"\bnetto\b", "Netto"),
        (r"\bkaufland\b", "Kaufland"),
        (r"\bspotify\b", "Spotify"),
        (r"\bnetflix\b", "Netflix"),
        (r"\bamazon\b", "Amazon"),
        (r"\bpaypal\b", "PayPal"),
        (r"\bdb vertrieb\b|\bdeutsche bahn\b", "Deutsche Bahn"),
        (r"\bbvg\b", "BVG"),
        (r"\blieferando\b", "Lieferando"),
        (r"\buber eats\b", "Uber Eats"),
        (r"\bapple(?: com bill| services)?\b", "Apple"),
        (r"\bedreams\b", "eDreams"),
        (r"\bchatgpt\b|\bopenai ireland\b", "OpenAI"),
        (r"\btoo good to go\b", "Too Good To Go"),
    )
)

_MERCHANT_PROFILES: dict[str, dict[str, Any]] = {
    "amazon": {
        "description": (
            "A multi-category marketplace. The statement does not include item details, so each "
            "purchase should be categorized individually unless it is identified as a recurring "
            "installment."
        ),
        "website": "https://www.amazon.de/",
        "multi_category": True,
    },
    "edreams": {
        "description": (
            "An online travel platform for flights, hotels, rail, packages, and car rental. "
            "A charge can also relate to an eDreams Prime membership."
        ),
        "website": "https://www.edreams.com/our-brand/",
        "multi_category": False,
    },
    "openai": {
        "description": (
            "OpenAI software services, including subscriptions and API usage."
        ),
        "website": "https://chatgpt.com/",
        "multi_category": False,
    },
    "too good to go": {
        "description": "Discounted surplus-food purchases through the Too Good To Go marketplace.",
        "website": "https://www.toogoodtogo.com/",
        "multi_category": False,
    },
}


def merchant_profile(merchant: Merchant | None) -> dict[str, Any] | None:
    if merchant is None:
        return None
    profile_key = {
        "openai ireland limited": "openai",
    }.get(merchant.normalized_name, merchant.normalized_name)
    profile = _MERCHANT_PROFILES.get(profile_key)
    return dict(profile) if profile else None


def is_multi_category_merchant(merchant: Merchant | None) -> bool:
    profile = merchant_profile(merchant)
    return bool(profile and profile.get("multi_category"))


def merchant_identity(record: NormalizedTransaction) -> tuple[str, str] | None:
    raw = record.ultimate_creditor or record.counterparty or record.description
    display = " ".join((raw or "").split()).strip()
    if not display:
        return None
    if is_ca_retailer(record.ultimate_creditor, record.counterparty, record.description):
        return normalized_text("C&A"), "C&A"
    searchable = f"{display} {record.description}"
    for pattern, canonical in _CANONICAL_MERCHANTS:
        if pattern.search(searchable):
            return normalized_text(canonical), canonical

    key = normalized_text(display)
    key = re.sub(r"^(?:card payment(?: to)?|kartenzahlung|paypal|pp|sumup)\s+", "", key)
    key = re.sub(r"\b(?:gmbh|ag|ug|ltd|limited|inc)\b", "", key)
    key = re.sub(r"\b\d{6,}\b", "", key)
    key = " ".join(key.split())[:240]
    return (key, display[:240]) if key else None


def refine_transaction_type(record: NormalizedTransaction) -> TransactionType:
    current = record.transaction_type
    if current not in {TransactionType.UNKNOWN, TransactionType.INCOME, TransactionType.EXPENSE}:
        return current
    text = normalized_text(
        " ".join(
            filter(
                None,
                (record.description, record.counterparty, record.ultimate_creditor),
            )
        )
    )
    if record.amount > 0 and any(
        phrase in text
        for phrase in ("refund", "erstattung", "rückzahlung", "reversal", "chargeback")
    ):
        return TransactionType.REFUND
    if record.amount < 0 and has_bank_account_fee_evidence(text):
        return TransactionType.FEE
    if current == TransactionType.UNKNOWN:
        if record.amount > 0:
            return TransactionType.INCOME
        if record.amount < 0:
            return TransactionType.EXPENSE
    return current


@dataclass(slots=True)
class ClassificationResult:
    category: Category
    confidence: Decimal
    source: str
    explanation: str
    evidence: dict[str, Any]
    review_required: bool


def _category(db: Session, name: str) -> Category | None:
    return db.scalar(select(Category).where(func.lower(Category.name) == name.casefold()))


def _rule_match(
    db: Session, record: NormalizedTransaction, merchant: Merchant | None
) -> tuple[Category, CategoryRule] | None:
    rules = db.scalars(
        select(CategoryRule)
        .where(CategoryRule.enabled.is_(True))
        .order_by(CategoryRule.priority, CategoryRule.created_at)
    ).all()
    fields = {
        RuleMatchField.DESCRIPTION: record.description,
        RuleMatchField.MERCHANT: merchant.display_name
        if merchant
        else (record.ultimate_creditor or record.counterparty or record.description),
        RuleMatchField.COUNTERPARTY: record.counterparty or "",
    }
    for rule in rules:
        candidate = fields[rule.match_field]
        flags = 0 if rule.case_sensitive else re.IGNORECASE
        try:
            matched = (
                re.search(rule.pattern, candidate, flags) is not None
                if rule.is_regex
                else (
                    rule.pattern in candidate
                    if rule.case_sensitive
                    else rule.pattern.casefold() in candidate.casefold()
                )
            )
        except re.error:
            continue
        if matched:
            return rule.category, rule
    return None


_CATEGORY_KEYWORDS: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "Groceries": (
        ("rewe", "edeka", "lidl", "aldi", "netto", "kaufland", "supermarket"),
        ("grocery", "lebensmittel", "supermarkt", "biomarkt"),
    ),
    "Restaurants & Cafes": (
        ("lieferando", "uber eats", "wolt", "mcdonald", "burger king", "starbucks"),
        ("restaurant", "cafe", "café", "bistro", "pizzeria", "takeaway"),
    ),
    "University Meals": (
        ("campus mensa", "studentenwerk mensa", "university cafeteria"),
        ("mensa", "cafeteria"),
    ),
    "Food Rescue": (
        ("too good to go",),
        ("food rescue", "surplus food"),
    ),
    "Transportation": (
        ("deutsche bahn", "db vertrieb", "bvg", "flixbus", "uber", "bolt"),
        ("taxi", "transport", "ticket", "tankstelle", "fuel", "parking", "parken"),
    ),
    "Subscriptions": (
        ("spotify", "netflix", "disney plus", "adobe", "google one", "icloud"),
        ("subscription", "membership", "abo ", "monthly plan"),
    ),
    "Health & Fitness": (
        ("apotheke", "pharmacy", "doctor", "arzt", "fitness", "gym"),
        ("medical", "health", "zahnarzt", "clinic", "krankenhaus"),
    ),
    "Travel": (
        ("airbnb", "booking com", "ryanair", "lufthansa", "easyjet"),
        ("hotel", "hostel", "airline", "flight", "ferien", "holiday"),
    ),
    "Online Travel Booking": (
        ("edreams", "opodo", "booking com"),
        ("travel booking", "flight booking"),
    ),
    "Electronics": (
        ("media markt", "mediamarkt", "saturn", "apple store"),
        ("electronics", "computer", "laptop"),
    ),
    "Shopping": (
        ("zalando", "ikea", "h m", "uniqlo", "decathlon"),
        ("shopping", "clothing", "fashion", "department store"),
    ),
    "Education": (
        ("udemy", "coursera", "skillshare"),
        ("university", "school", "course", "tuition", "bücher"),
    ),
    "Entertainment": (
        ("steam", "playstation", "cinemaxx", "uci kino"),
        ("cinema", "kino", "theater", "concert", "game"),
    ),
    "Insurance": (
        (),
        ("insurance", "versicherung", "haftpflicht"),
    ),
    "Housing": (
        (),
        ("utility", "strom", "gas bill", "nebenkosten"),
    ),
    "Rent": (
        ("rent", "miete"),
        ("landlord",),
    ),
    "AI & Software": (
        ("chatgpt", "openai", "github copilot"),
        ("ai subscription", "software subscription"),
    ),
    "Administrative Fees": (
        (),
        ("bank fee", "service fee", "gebühr", "entgelt"),
    ),
}


def _keyword_match(db: Session, text: str) -> tuple[Category, Decimal, str] | None:
    matches: list[tuple[Category, Decimal, str]] = []
    for category_name, (strong, descriptive) in _CATEGORY_KEYWORDS.items():
        category = _category(db, category_name)
        if category is None:
            continue
        strong_match = next((phrase for phrase in strong if phrase in text), None)
        descriptive_match = next((phrase for phrase in descriptive if phrase in text), None)
        if strong_match:
            matches.append((category, Decimal("0.94"), strong_match))
        elif descriptive_match:
            matches.append((category, Decimal("0.86"), descriptive_match))
    if not matches:
        return None
    matches.sort(key=lambda item: item[1], reverse=True)
    if len(matches) > 1 and matches[0][1] == matches[1][1]:
        return None
    return matches[0]


def _history_match(
    db: Session, merchant: Merchant, uncategorized: Category
) -> tuple[Category, Decimal, int, int] | None:
    rows = db.execute(
        select(Transaction.category_id, func.count(Transaction.id))
        .where(
            Transaction.merchant_id == merchant.id,
            Transaction.category_id.is_not(None),
            Transaction.category_id != uncategorized.id,
        )
        .group_by(Transaction.category_id)
        .order_by(func.count(Transaction.id).desc())
    ).all()
    if not rows:
        return None
    total = sum(count for _, count in rows)
    category_id, count = rows[0]
    ratio = Decimal(count) / Decimal(total)
    category = db.get(Category, category_id)
    if category is None or count < 2 or ratio < Decimal("0.75"):
        return None
    confidence = Decimal("0.92") if count >= 3 and ratio >= Decimal("0.90") else Decimal("0.82")
    return category, confidence, count, total


def _refund_match(
    db: Session, record: NormalizedTransaction, merchant: Merchant | None
) -> Category | None:
    if merchant is None or record.amount <= 0:
        return None
    return db.scalar(
        select(Category)
        .join(Transaction, Transaction.category_id == Category.id)
        .where(
            Transaction.merchant_id == merchant.id,
            Transaction.transaction_type == TransactionType.EXPENSE,
            Transaction.currency == record.currency,
            Transaction.amount == -record.amount,
            Transaction.posting_date <= record.posting_date,
            Transaction.posting_date >= record.posting_date - timedelta(days=180),
        )
        .order_by(Transaction.posting_date.desc())
        .limit(1)
    )


def classify_saved_preferences(
    db: Session, record: NormalizedTransaction, merchant: Merchant | None,
) -> ClassificationResult | None:
    if is_multi_category_merchant(merchant):
        return None
    rule_match = _rule_match(db, record, merchant)
    if rule_match:
        category, rule = rule_match
        return ClassificationResult(
            category, Decimal("0.99"), "user_rule",
            f"Matched your rule “{rule.name}”.",
            {"rule_id": rule.id, "field": rule.match_field.value, "pattern": rule.pattern},
            record.needs_review,
        )
    if merchant and merchant.default_category:
        return ClassificationResult(
            merchant.default_category, Decimal("0.99"), "merchant_profile",
            f"Used the saved category for {merchant.display_name}.",
            {"merchant_id": merchant.id}, record.needs_review,
        )
    return None


def classify_record(
    db: Session,
    record: NormalizedTransaction,
    merchant: Merchant | None,
    suggested_category: Category | None = None,
) -> ClassificationResult:
    uncategorized = _category(db, "Uncategorized")
    if uncategorized is None:
        raise RuntimeError("The Uncategorized system category is missing")

    record.transaction_type = refine_transaction_type(record)
    if record.transaction_type == TransactionType.TRANSFER:
        return ClassificationResult(
            uncategorized,
            Decimal("1.00"),
            "transaction_type",
            "Detected as a transfer; transfers are excluded from spending categories.",
            {"transaction_type": "transfer"},
            record.needs_review,
        )

    if is_multi_category_merchant(merchant):
        return ClassificationResult(
            uncategorized,
            Decimal("0.00"),
            "multi_category_review",
            (
                f"{merchant.display_name} sells across multiple categories; "
                "this purchase needs an item-level category."
            ),
            {"merchant_id": merchant.id, "multi_category": True},
            record.is_finalized,
        )

    if preference := classify_saved_preferences(db, record, merchant):
        return preference

    if record.transaction_type == TransactionType.REFUND:
        refunded_category = _refund_match(db, record, merchant)
        if refunded_category:
            return ClassificationResult(
                refunded_category,
                Decimal("0.96"),
                "refund_match",
                "Matched a previous purchase from the same merchant with the same amount.",
                {"amount": format(record.amount, "f"), "lookback_days": 180},
                record.needs_review,
            )

    if suggested_category:
        return ClassificationResult(
            suggested_category,
            Decimal("0.92"),
            "source_category",
            "Used the category supplied by the statement enrichment file.",
            {"suggested_category": suggested_category.name},
            record.needs_review,
        )

    combined_text = normalized_text(
        " ".join(
            filter(
                None,
                (
                    merchant.display_name if merchant else None,
                    record.description,
                    record.counterparty,
                    record.ultimate_creditor,
                ),
            )
        )
    )
    if record.transaction_type == TransactionType.FEE:
        fee_category = _category(db, "Administrative Fees")
        if fee_category:
            return ClassificationResult(
                fee_category,
                Decimal("0.98"),
                "transaction_type",
                "Detected as a bank or service fee.",
                {"transaction_type": "fee"},
                record.needs_review,
            )
    if record.transaction_type == TransactionType.INCOME:
        salary = any(word in combined_text for word in ("salary", "payroll", "gehalt", "lohn"))
        income_category = _category(db, "Salary" if salary else "Other Income")
        if income_category:
            confidence = Decimal("0.96") if salary else Decimal("0.78")
            return ClassificationResult(
                income_category,
                confidence,
                "income_pattern",
                "Detected a salary payment."
                if salary
                else "Detected incoming money without a specific income rule.",
                {"salary_keyword": salary},
                record.needs_review or confidence < AUTO_APPLY_CONFIDENCE,
            )

    keyword = _keyword_match(db, combined_text)
    if keyword:
        category, confidence, phrase = keyword
        return ClassificationResult(
            category,
            confidence,
            "merchant_keyword",
            f"Category evidence matched “{phrase}”.",
            {"matched_phrase": phrase, "merchant": merchant.display_name if merchant else None},
            record.needs_review or confidence < AUTO_APPLY_CONFIDENCE,
        )

    if merchant:
        history = _history_match(db, merchant, uncategorized)
        if history:
            category, confidence, count, total = history
            return ClassificationResult(
                category,
                confidence,
                "merchant_history",
                (
                    f"Based on {count} of {total} previously categorized transactions "
                    "from this merchant."
                ),
                {"merchant_id": merchant.id, "matching_count": count, "history_count": total},
                record.needs_review or confidence < AUTO_APPLY_CONFIDENCE,
            )

    return ClassificationResult(
        uncategorized,
        Decimal("0.00"),
        "unclassified",
        "No reliable category evidence was found.",
        {"merchant": merchant.display_name if merchant else None},
        record.transaction_type not in {TransactionType.TRANSFER, TransactionType.ADJUSTMENT},
    )


def classify_transaction(
    db: Session, transaction: Transaction
) -> tuple[TransactionType, ClassificationResult]:
    record = NormalizedTransaction(
        institution=transaction.account.institution,
        format_key="existing_transaction",
        account_external_id=transaction.account.external_id,
        account_name=transaction.account.name,
        source_uid=transaction.source_uid,
        posting_date=transaction.posting_date,
        transaction_date=transaction.transaction_date,
        amount=transaction.amount,
        fee_amount=transaction.fee_amount,
        currency=transaction.currency,
        description=transaction.original_description,
        counterparty=transaction.counterparty,
        ultimate_creditor=transaction.ultimate_creditor,
        status=transaction.status if transaction.status else TransactionStatus.UNKNOWN,
        transaction_type=transaction.transaction_type,
        balance_after=transaction.balance_after,
        metadata=transaction.raw_metadata or {},
        needs_review=False,
    )
    suggested_name = record.metadata.get("suggested_category")
    suggested = _category(db, str(suggested_name)) if suggested_name else None
    result = classify_record(db, record, transaction.merchant, suggested)
    return record.transaction_type, result


def enforce_multi_category_safety(db: Session) -> int:
    uncategorized = _category(db, "Uncategorized")
    if uncategorized is None:
        return 0
    keys = [key for key, profile in _MERCHANT_PROFILES.items() if profile.get("multi_category")]
    merchants = db.scalars(select(Merchant).where(Merchant.normalized_name.in_(keys))).all()
    if not merchants:
        return 0
    merchant_ids = {merchant.id for merchant in merchants}
    for merchant in merchants:
        merchant.default_category = None
    transactions = db.scalars(
        select(Transaction).where(
            Transaction.merchant_id.in_(merchant_ids),
            or_(
                Transaction.classification_source.is_(None),
                Transaction.classification_source != "manual",
            ),
        )
    ).all()
    updated = 0
    local_mode = get_settings().classification_mode == "local_ml"
    if local_mode:
        from .spending_classifier import _confirmed_purchase_labels, _purchase_evidence

        confirmed_labels, rent_keys, history_paths, _ = _confirmed_purchase_labels(db)
    for transaction in transactions:
        if transaction.splits or transaction.classification_source in {"refund_match", "fully_refunded"}:
            continue
        if (transaction.classification_evidence or {}).get("manual") is True:
            continue
        if local_mode and (
            transaction.amount >= 0
            or transaction.transaction_type not in {TransactionType.EXPENSE, TransactionType.FEE}
        ):
            continue
        if local_mode and transaction.classification_source in {"local_explicit_evidence", "local_student_detail"}:
            if _purchase_evidence(transaction, confirmed_labels, rent_keys, history_paths)[0]:
                continue
        transaction.category = None if local_mode else uncategorized
        transaction.classification_confidence = None if local_mode else Decimal("0")
        transaction.classification_source = "multi_category_review"
        transaction.classification_explanation = (
            f"{transaction.merchant.display_name} sells across multiple categories; "
            "categorize this purchase using the item or order purpose."
        )
        transaction.classification_evidence = {
            "merchant_id": transaction.merchant_id,
            "multi_category": True,
        }
        transaction.needs_review = transaction.is_finalized
        if transaction.is_finalized and not any(
            review.status == ReviewStatus.OPEN for review in transaction.reviews
        ):
            db.add(
                TransactionReview(
                    transaction=transaction,
                    reason="multi_category_merchant",
                    details={"merchant": transaction.merchant.display_name},
                )
            )
        updated += 1
    return updated
