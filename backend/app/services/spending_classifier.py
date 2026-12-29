"""Classify booked spending and constrain local model details to bank evidence."""

import logging
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from ..config import get_settings
from ..private_rules import local_rules, without_local_rules
from ..models import Budget, Category, CategoryRule, Merchant, MLModelRun, MonthlyForecastDefaults, MonthlyPlan, RecurringPayment, ReviewStatus, Transaction, TransactionReview, TransactionSplit, TransactionType, utcnow
from ..taxonomy import RENT, RENTAL_DEPOSIT, canonical_path, ensure_category_path
from .categorization import is_multi_category_merchant
from .monthly import cash_effect, category_path, forecast_dates, spending_category_group, spending_parts
from .purchase_evidence import detail_evidence_path, purchase_path, supports_detail


_LOG = logging.getLogger(__name__)
_PROTECTED = {
    "manual", "user_rule", "rule", "category_rule", "merchant_profile", "source_category",
    "refund_match", "fully_refunded",
}
_VAGUE = {"unidentified expense", "marketplace purchases", "online shopping", "other", "uncategorized"}
_CLASSIFICATION_REVIEWS = {"ambiguous_classification", "multi_category_merchant"}
_LEGACY_INFERRED = {"merchant_history", "local_ml_consensus", "local_ml_best_available"}
_RENT_REFERENCE = re.compile(
    r"(?:januar(?:y)?|februar(?:y)?|märz|march|april|mai|may|juni|june|juli|july|august|"
    r"september|oktober|october|november|dezember|december)\s+20\d{2}",
    re.IGNORECASE,
)
RentKey = tuple[str, str, str, Decimal]


def _match_confirmed_occurrences(
    payments: list[RecurringPayment], booked: list[Transaction], selected: set[str],
) -> None:
    if not selected:
        return
    by_id = {tx.id: tx for tx in booked if cash_effect(tx) < 0}
    claimed_ids = {
        tx_id for payment in payments
        for tx_id in ((payment.metadata_json or {}).get("matched_transactions") or {}).values()
    }
    available = defaultdict(list)
    for tx in booked:
        if (tx.merchant_id and tx.id not in claimed_ids and tx.id in by_id
                and "fully_refunded" not in (tx.tags or [])):
            available[tx.account_id, tx.merchant_id, tx.currency, tx.posting_date].append(tx)
    dates = [by_id[tx_id].posting_date for tx_id in selected if tx_id in by_id]
    if not dates:
        return
    margin = timedelta(days=3)
    start, end = min(dates) - margin, max(dates) + margin + timedelta(days=1)
    claims = defaultdict(list)
    for payment in payments:
        settings = payment.metadata_json or {}
        if not payment.active or settings.get("automatic_matching") is False:
            continue
        links = settings.get("matched_transactions") or {}
        previous = [
            by_id[tx_id] for tx_id in set(links.values()) if tx_id in by_id
            and abs(-cash_effect(by_id[tx_id]) - payment.expected_amount) <= Decimal("0.01")
            and "fully_refunded" not in (by_id[tx_id].tags or [])
        ]
        identities = {(tx.account_id, tx.merchant_id, tx.currency) for tx in previous}
        if len({tx.posting_date for tx in previous}) < 2 or len(identities) != 1:
            continue
        identity = next(iter(identities))
        if (identity[1] is None or payment.currency != identity[2]
                or (payment.merchant_id and payment.merchant_id != identity[1])):
            continue
        tolerance = Decimal("0.01") if settings.get("kind") == "installment" else Decimal(0)
        planned_path = purchase_path(Transaction(
            amount=-payment.expected_amount, transaction_type=TransactionType.EXPENSE,
            original_description=payment.display_name, raw_metadata={"item_title": payment.display_name},
        ))
        for due in forecast_dates(payment, start, end):
            if due.isoformat() in links:
                continue
            candidates = []
            for offset in range(-3, 4):
                for tx in available.get((*identity, due + timedelta(days=offset)), ()):
                    if abs(-cash_effect(tx) - payment.expected_amount) > tolerance:
                        continue
                    statement_path = purchase_path(tx) if planned_path else None
                    if statement_path and planned_path:
                        shared_depth = min(len(statement_path), len(planned_path))
                        if statement_path[:shared_depth] != planned_path[:shared_depth]:
                            continue
                    candidates.append(tx)
            for tx in candidates:
                claims[tx.id].append((payment, due, len(candidates)))
    for tx_id in selected & claims.keys():
        if len(claims[tx_id]) != 1:
            continue
        payment, due, candidate_count = claims[tx_id][0]
        tx = by_id[tx_id]
        if (candidate_count != 1 or tx.splits or (tx.classification_source in _PROTECTED
                and not housing_conflict(tx, purchase_path(tx)))
                or (tx.classification_evidence or {}).get("manual") is True):
            continue
        settings = payment.metadata_json or {}
        links = {**(settings.get("matched_transactions") or {}), due.isoformat(): tx_id}
        automatic = {*(settings.get("automatic_match_ids") or []), tx_id}
        payment.metadata_json = {**settings, "matched_transactions": links,
                                 "automatic_match_ids": sorted(automatic)}


class SpendingReviewGroup(StrEnum):
    MARKETPLACE = "marketplace"
    BANK_PAYMENT = "bank_payment"
    CASH = "cash"
    NAMED_PAYEE = "named_payee"
    MISSING_DETAILS = "missing_details"
    LEGACY = "legacy"


class DetailModelUnavailable(RuntimeError):
    pass


def _student_details(db: Session, transactions: list[Transaction], *, required: bool = False) -> dict[str, tuple[list[str], float]]:
    if not transactions:
        return {}
    settings = get_settings()
    run = db.scalar(
        select(MLModelRun)
        .where(
            MLModelRun.status == "completed",
            MLModelRun.embedding_model == settings.embedding_model,
            MLModelRun.config_json["kind"].as_string() == "spending_details",
            MLModelRun.metrics_json["student"]["trained"].as_boolean().is_(True),
        )
        .order_by(MLModelRun.created_at.desc())
        .limit(1)
    )
    if not run:
        if required:
            raise DetailModelUnavailable("No trained local category model is available.")
        return {}
    checkpoint = settings.model_directory.resolve() / "student" / f"{run.id}.pt"
    if not checkpoint.is_file():
        if required:
            raise DetailModelUnavailable("The local category model file could not be found.")
        return {}
    merchant_ids = {tx.merchant_id for tx in transactions if tx.merchant_id}
    counts = dict(db.execute(
        select(Transaction.merchant_id, func.count()).where(
            Transaction.is_finalized.is_(True), Transaction.merchant_id.in_(merchant_ids),
            Transaction.transaction_type.not_in({TransactionType.TRANSFER, TransactionType.ADJUSTMENT}),
        ).group_by(Transaction.merchant_id)
    ).all())
    try:
        from .local_ml import predict_import_details

        predictions = predict_import_details(checkpoint, transactions, counts)
    except Exception as error:
        # A missing or incompatible local artifact must not fail the import.
        _LOG.warning("Local category refinement unavailable (%s)", type(error).__name__)
        if required:
            raise DetailModelUnavailable("The local category model could not run. Check its local files.") from error
        return {}
    return {tx.id: result for tx, result in zip(transactions, predictions, strict=True)}


def _confirmed_purchase_labels(
    db: Session, payments: list[RecurringPayment] | None = None,
) -> tuple[dict[str, set[str]], set[RentKey], dict[str, set[tuple[str, ...]]], set[str]]:
    labels: dict[str, set[str]] = defaultdict(set)
    rent_dates = defaultdict(set)
    history_paths: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    automatically_matched = set()
    if payments is None:
        payments = list(db.scalars(select(RecurringPayment).where(RecurringPayment.confirmed.is_(True))))
    for payment in payments:
        settings = payment.metadata_json or {}
        links = settings.get("matched_transactions") or {}
        automatic_ids = set(settings.get("automatic_match_ids") or []) & set(links.values())
        automatically_matched.update(automatic_ids)
        if automatic_ids:
            paths = set()
            manual_paths = set()
            for tx_id in set(links.values()) - automatic_ids:
                linked = db.get(Transaction, tx_id)
                if linked and not linked.splits and linked.category and linked.is_finalized:
                    path = []
                    node = linked.category
                    seen = set()
                    while node and node.name != "Expenses" and node.id not in seen:
                        seen.add(node.id)
                        path.append(node.name)
                        node = node.parent
                    if node and node.name == "Expenses" and path:
                        canonical = canonical_path(["Expenses", *reversed(path)])
                        if canonical:
                            paths.add(tuple(canonical))
                            if linked.classification_source == "manual":
                                manual_paths.add(tuple(canonical))
            for tx_id in automatic_ids:
                history_paths[tx_id].update(manual_paths or paths)
        for transaction_id in links.values():
            labels[transaction_id].add(payment.display_name)
            if payment.display_name.casefold().strip() in {"rent", "miete"}:
                linked = db.get(Transaction, transaction_id)
                if linked and linked.is_finalized and linked.merchant_id and linked.amount < 0:
                    rent_dates[linked.account_id, linked.merchant_id, linked.currency, linked.amount].add(linked.posting_date)
    return labels, {key for key, dates in rent_dates.items() if len(dates) >= 2}, history_paths, automatically_matched


def _purchase_evidence(
    tx: Transaction, confirmed_labels: dict[str, set[str]], rent_keys: set[RentKey],
    history_paths: dict[str, set[tuple[str, ...]]] | None = None,
) -> tuple[list[str] | None, str]:
    path = purchase_path(tx)
    previous_paths = history_paths.get(tx.id, set()) if history_paths else set()
    if not tx.user_note and len(previous_paths) == 1 and len(confirmed_labels.get(tx.id, set())) == 1:
        prior = list(next(iter(previous_paths)))
        if path and len(prior) > len(path) and prior[:len(path)] == path:
            return prior, "confirmed_payment"
    if path:
        return path, "statement"
    if tx.merchant_id and not tx.user_note and tx.id not in confirmed_labels and (
        tx.account_id, tx.merchant_id, tx.currency, tx.amount
    ) in rent_keys:
        reference = re.split(r"\bDATUM\b|·", tx.original_description, maxsplit=1, flags=re.IGNORECASE)[0].strip()
        if _RENT_REFERENCE.fullmatch(reference):
            return ["Expenses", RENT], "rent_history"
        if re.match(r"kaution\b", reference, re.IGNORECASE):
            return ["Expenses", RENTAL_DEPOSIT], "rent_history"
    labels = confirmed_labels.get(tx.id, set())
    if tx.user_note:
        labels = {tx.user_note}
        source = "purchase_note"
    else:
        source = "confirmed_payment"
    if len(labels) == 1:
        label = next(iter(labels))
        path = purchase_path(Transaction(
            amount=tx.amount, transaction_type=tx.transaction_type,
            original_description=label, raw_metadata={"item_title": label},
        ))
        if path:
            return path, source
    if not tx.user_note and len(previous_paths) == 1:
        return list(next(iter(previous_paths))), "confirmed_payment"
    return None, source if len(labels) == 1 else "statement"


def _correction_key(tx: Transaction):
    """Keep local evidence narrow. Two branches or two accounts need independent examples."""
    if not tx.merchant_id or tx.user_note or is_multi_category_merchant(tx.merchant):
        return None
    fields = (tx.ultimate_creditor, tx.counterparty, tx.original_description)
    if any(re.search(r"\b(?:amazon|amzn|ebay|temu|paypal|klarna|stripe|sumup|apple pay|google pay)\b",
                     value or "", re.I) for value in fields):
        return None
    identity = " ".join((next((value for value in fields if value), "")).casefold().split())
    if (len(identity) < 5 or not any(c.isalpha() for c in identity)
            or re.fullmatch(r"(?:unknown|bank|online|card|debit|credit|pos|purchase|payment|transfer|transaction|kartenzahlung|zahlung|\s|\d)+", identity)):
        return None
    return tx.account_id, tx.currency, tx.merchant_id, identity


def _confirmed_corrections(booked):
    dates = defaultdict(set)
    paths = defaultdict(set)
    visits = defaultdict(set)
    prices = defaultdict(set)
    mixed = set()
    for tx in booked:
        key = _correction_key(tx)
        if not key or "fully_refunded" in (tx.tags or []):
            continue
        if tx.splits or (tx.raw_metadata or {}).get("item_title"):
            mixed.add(key)
        if tx.classification_source != "manual" and not (tx.classification_evidence or {}).get("manual"):
            continue
        names, seen = [], set()
        node = tx.category
        while node and node.id not in seen:
            names.insert(0, node.name)
            seen.add(node.id)
            node = node.parent
        path = canonical_path(names) if len(names) >= 2 and names[0] == "Expenses" and not tx.splits else None
        paths[key].add(tuple(path or ()))
        dates[key, tx.amount].add(tx.posting_date)
        visits[key].add(tx.posting_date)
        prices[key].add(tx.amount)
    exact, ranges = {}, {}
    for (key, amount), days in dates.items():
        if key in mixed or len(paths[key]) != 1 or () in paths[key]:
            continue
        path = next(iter(paths[key]))
        if len(days) >= 2:
            exact[key, amount] = path
        # A range requires independent visits and varying prices. Never
        # extrapolate beyond what the user has confirmed for this identity.
        if (len(visits[key]) >= 3 and len(prices[key]) >= 2
                and path[1] not in {RENT, RENTAL_DEPOSIT} and len(path) >= 3):
            ranges[key] = (min(prices[key]), max(prices[key]), path)
    return exact, ranges


def _learned_path(tx, corrections):
    exact, ranges = corrections
    key = _correction_key(tx)
    if path := exact.get((key, tx.amount)):
        return path, "exact"
    if key in ranges:
        low, high, path = ranges[key]
        if low <= tx.amount <= high:
            return path, "range"
    return None, None


def housing_conflict(tx, path):
    """Only override a merchant default when the payment itself identifies housing."""
    if not path or not tx.category or tx.classification_source != "merchant_profile":
        return False
    if {tx.category.name, path[1]} != {RENT, RENTAL_DEPOSIT}:
        return False
    text = tx.original_description or ""
    rent = bool(re.search(r"\b(?:miete|rent|wohnungsmiete|kaltmiete|warmmiete)\b", text, re.I))
    deposit = bool(re.search(r"\b(?:mietkaution|wohnungskaution|kaution\w*|deposit)\b", text, re.I))
    return (path[1] == RENT and rent and not deposit) or (path[1] == RENTAL_DEPOSIT and deposit)


def apply_purchase_categories(
    db: Session, transactions: list[Transaction], *, review_unresolved: bool = True, use_student: bool = True,
    require_student: bool = False,
) -> dict[str, int]:
    anchored: list[tuple[Transaction, list[str]]] = []
    payments = list(db.scalars(select(RecurringPayment).where(RecurringPayment.confirmed.is_(True))))
    booked = list(db.scalars(select(Transaction).options(
        selectinload(Transaction.merchant), selectinload(Transaction.splits), selectinload(Transaction.category),
    ).where(
        Transaction.is_finalized.is_(True),
        Transaction.transaction_type.in_({TransactionType.EXPENSE, TransactionType.FEE}),
    )))
    _match_confirmed_occurrences(payments, booked, {tx.id for tx in transactions})
    confirmed_labels, rent_keys, history_paths, auto_matched = _confirmed_purchase_labels(db, payments)
    corrections = _confirmed_corrections(booked)
    learned_methods = {}
    evidence_sources = {}
    counts: dict[str, int] = defaultdict(int)
    protected_categories = set(db.scalars(select(Budget.category_id)))
    protected_categories.update(db.scalars(select(CategoryRule.category_id)))
    protected_categories.update(db.scalars(select(Merchant.default_category_id)))
    for settings in (MonthlyPlan, MonthlyForecastDefaults):
        for selected in db.scalars(select(settings.living_category_ids)):
            protected_categories.update(selected or [])
    for metadata in db.scalars(select(RecurringPayment.metadata_json)):
        protected_categories.add((metadata or {}).get("category_id"))

    evidence_dates = defaultdict(set)
    evidence_members = defaultdict(set)
    assigned_dates = defaultdict(set)
    evidence_transactions = defaultdict(list)
    batch_ids = {tx.id for tx in transactions} if review_unresolved else set()
    batch_purposes = set()
    for tx in booked:
        if tx.category_id:
            assigned_dates[tx.category_id].add(tx.posting_date)
        if "fully_refunded" in (tx.tags or []):
            continue
        evidence, source = _purchase_evidence(tx, confirmed_labels, rent_keys, history_paths)
        if (not evidence and any(corrections) and tx.id not in confirmed_labels and not tx.user_note
                and not any((tx.raw_metadata or {}).get(field) for field in ("merchant_category_code", "item_title", "purpose_code"))
                and (not tx.category_id or tx.classification_source == "local_correction")):
            learned, method = _learned_path(tx, corrections)
            if learned:
                evidence, source = list(learned), "local_correction"
                learned_methods[tx.id] = method
        if evidence:
            evidence_sources[tx.id] = (evidence, source)
            detail = detail_evidence_path(tx, evidence)
            if review_unresolved and tx.id in batch_ids:
                batch_purposes.add(tuple(detail[:3]))
            if review_unresolved and len(detail) >= 4:
                evidence_transactions[tuple(detail)].append(tx)
            for length in range(3, len(detail) + 1):
                prefix = tuple(detail[:length])
                evidence_dates[prefix].add(tx.posting_date)
                evidence_members[prefix].add(tx.id)
    if review_unresolved:
        transactions = transactions + [
            previous for path in evidence_transactions
            if path[:3] in batch_purposes and len(evidence_dates[path]) >= 2
            for previous in evidence_transactions[path]
            if previous.id not in batch_ids
            and (not previous.category_id or previous.needs_review
                 or (previous.classification_evidence or {}).get("path") != list(path))
        ]
    for tx in transactions:
        path, _ = evidence_sources.get(tx.id, (None, "statement"))
        if (
            not tx.is_finalized or tx.amount >= 0
            or tx.transaction_type not in {TransactionType.EXPENSE, TransactionType.FEE}
            or (tx.classification_source in _PROTECTED and not housing_conflict(tx, path)) or tx.splits
            or (tx.classification_evidence or {}).get("manual") is True
            or "fully_refunded" in (tx.tags or [])
        ):
            continue
        counts["reviewed"] += 1
        if path:
            anchored.append((tx, path))
        elif review_unresolved or tx.classification_source == "local_correction":
            if tx.classification_source == "local_correction":
                tx.category = None
                tx.classification_confidence = None
                tx.classification_evidence = {}
                counts["changed"] += 1
                if not any(r.status == ReviewStatus.OPEN and r.reason in _CLASSIFICATION_REVIEWS for r in tx.reviews):
                    db.add(TransactionReview(transaction=tx, status=ReviewStatus.OPEN,
                                             reason="ambiguous_classification", details={"conflicting_corrections": True}))
            tx.needs_review = True
            tx.classification_source = "unclassified"
            tx.classification_explanation = "The statement does not identify a spending category with enough certainty."
            counts["unresolved"] += 1
        elif (
            tx.category
            and tx.category.name.casefold() == (tx.counterparty or "").casefold()
            and tx.category.name.casefold().startswith("landesbank ")
            and tx.ultimate_creditor and tx.ultimate_creditor != tx.counterparty
        ):
            tx.category = None
            tx.needs_review = True
            tx.classification_source = "unclassified"
            tx.classification_confidence = None
            tx.classification_explanation = "The statement identifies a card processor but does not establish a purchase category."
            tx.classification_evidence = {}
            counts["changed"] += 1

    candidates = [tx for tx, path in anchored if len(path) <= 3] if use_student else []
    predictions = _student_details(db, candidates, required=True) if require_student else _student_details(db, candidates)
    counts["model_predictions"] = sum(score > 0 for _, score in predictions.values())
    for tx, anchor in anchored:
        proposed, score = predictions.get(tx.id, ([], 0.0))
        proposed = canonical_path(proposed) or []
        if (score >= get_settings().ml_student_suggestion_threshold and proposed[:len(anchor)] == anchor
                and supports_detail(tx, anchor, proposed)):
            for length in range(max(3, len(anchor) + 1), len(proposed) + 1):
                prefix = tuple(proposed[:length])
                evidence_dates[prefix].add(tx.posting_date)
                evidence_members[prefix].add(tx.id)
    for tx, anchor in anchored:
        proposed, score = predictions.get(tx.id, ([], 0.0))
        proposed = canonical_path(proposed) or []
        from_model = (
            evidence_sources[tx.id][1] != "local_correction" and
            score >= get_settings().ml_student_suggestion_threshold
            and len(proposed) > len(anchor)
            and proposed[:len(anchor)] == anchor
            and all(part.casefold() not in _VAGUE for part in proposed[len(anchor):])
            and supports_detail(tx, anchor, proposed)
        )
        source = evidence_sources[tx.id][1]
        path = anchor if source == "local_correction" else proposed if from_model else detail_evidence_path(tx, anchor)
        current = []
        node = tx.category
        seen = set()
        while node and node.id not in seen:
            seen.add(node.id)
            current.insert(0, node.name)
            node = node.parent
        while source != "local_correction" and len(path) >= 4 and (
            len(evidence_dates[tuple(path)]) < 2
            or not evidence_members[tuple(path[:-1])] - evidence_members[tuple(path)]
        ):
            path = path[:-1]
        if tx.id not in batch_ids and len(current) > len(path) and current[:len(path)] == path and (
            tx.category_id in protected_categories or (
                len(assigned_dates[tx.category_id]) >= 2 and supports_detail(tx, path, current)
            )
        ):
            continue
        category = ensure_category_path(db, path)
        changed = tx.category_id != category.id
        counts["changed"] += int(changed)
        model_refined = from_model and len(path) > len(anchor)
        counts["student_refined"] += int(changed and model_refined)
        bank_review = tx.classification_source == "transaction_type" and tx.needs_review
        tx.category = category
        tx.classification_source = "local_student_detail" if model_refined else "local_explicit_evidence"
        tx.classification_confidence = Decimal(str(round(score, 4))) if model_refined else Decimal("0.99")
        if source == "statement" and local_rules().model_fields_set:
            with without_local_rules():
                public = purchase_path(tx)
                if public != anchor or (len(path) > len(anchor) and not supports_detail(tx, anchor, path)):
                    source = "local_preference"
        if source in {"local_correction", "local_preference"}:
            tx.classification_source = source
            tx.classification_confidence = None
            counts["learned"] += int(source == "local_correction")
        tx.classification_explanation = {
            "local_preference": "This category uses a merchant preference saved on this installation.",
            "local_correction": "Your manual choices on separate dates agree for this account, merchant and amount.",
            "purchase_note": "Your purchase note identifies this category.",
            "confirmed_payment": "You linked this transaction to a confirmed payment with a named purpose.",
            "rent_history": "The payment reference and repeated confirmed payments identify this housing cost.",
        }.get(source, "The local model refined a category supported by the statement." if model_refined
              else "The transaction description or merchant identifies this category.")
        if source == "confirmed_payment" and tx.id in auto_matched:
            tx.classification_explanation = "The account, merchant, amount and date match a confirmed payment."
        if learned_methods.get(tx.id) == "range":
            tx.classification_explanation = "At least three visits with different prices share your category. This amount is within that range."
        dismissed = (tx.classification_evidence or {}).get("dismissed_path")
        tx.classification_evidence = {"path": path, "evidence_source": source}
        if dismissed:
            tx.classification_evidence["dismissed_path"] = dismissed
        if tx.id in learned_methods:
            tx.classification_evidence["match"] = learned_methods[tx.id]
        if source == "statement":
            tx.classification_evidence["bank_evidence_path"] = anchor if model_refined else path
        tx.needs_review = bank_review
        for review in tx.reviews:
            if review.status != ReviewStatus.OPEN:
                continue
            if review.reason in _CLASSIFICATION_REVIEWS:
                review.status = ReviewStatus.RESOLVED
                review.resolved_at = utcnow()
                review.resolution = tx.classification_explanation
            else:
                tx.needs_review = True
    return dict(counts)


def _historical_spending(db: Session) -> list[Transaction]:
    return list(db.scalars(
        select(Transaction).options(
            selectinload(Transaction.reviews), selectinload(Transaction.category),
            selectinload(Transaction.merchant),
            selectinload(Transaction.splits).selectinload(TransactionSplit.category),
        )
        .where(
            Transaction.is_finalized.is_(True),
            Transaction.amount < 0,
            Transaction.transaction_type.in_({TransactionType.EXPENSE, TransactionType.FEE}),
        )
    ))


def _unresolved_category(tx: Transaction, categories: dict[str, Category]) -> str | None:
    if "fully_refunded" in (tx.tags or []):
        return None
    unresolved = [
        category for category, amount in spending_parts(tx)
        if spending_category_group(tx, amount, category_path(category, categories)) == "Uncategorized"
    ]
    if any(category is None or category.name == "Uncategorized" for category in unresolved):
        return "missing"
    return "legacy" if unresolved else None


def spending_review_members(db: Session) -> dict[SpendingReviewGroup, set[str]]:
    categories = {category.id: category for category in db.scalars(select(Category))}
    groups: dict[SpendingReviewGroup, set[str]] = defaultdict(set)
    for tx in _historical_spending(db):
        unresolved = _unresolved_category(tx, categories)
        if unresolved is None:
            continue
        metadata = tx.raw_metadata or {}
        bank_code = str(metadata.get("bank_transaction_code") or "")
        if unresolved == "legacy":
            group = SpendingReviewGroup.LEGACY
        elif not metadata.get("item_title") and (
            tx.classification_source == "multi_category_review" or is_multi_category_merchant(tx.merchant)
        ):
            group = SpendingReviewGroup.MARKETPLACE
        elif "/CWDL/" in bank_code or metadata.get("type") == "Cash Withdrawal":
            group = SpendingReviewGroup.CASH
        elif bank_code.startswith(("PMNT/ICDT/ESCT", "PMNT/IRCT/ESCT")):
            group = SpendingReviewGroup.BANK_PAYMENT
        elif tx.ultimate_creditor or tx.counterparty:
            group = SpendingReviewGroup.NAMED_PAYEE
        else:
            group = SpendingReviewGroup.MISSING_DETAILS
        groups[group].add(tx.id)
    return groups


def apply_bank_evidence(db: Session) -> dict[str, int]:
    """Revisit historical expenses supported by the raw statement fields."""
    return apply_purchase_categories(db, _historical_spending(db), review_unresolved=False, use_student=False)


def classify_existing_spending(db: Session) -> dict[str, int]:
    transactions = _historical_spending(db)
    existing = set(db.scalars(select(Category.id)))
    result = apply_purchase_categories(db, transactions, review_unresolved=False)
    db.flush()
    categories = {category.id: category for category in db.scalars(select(Category))}
    unclassified = 0
    legacy_categories = 0
    for tx in transactions:
        unresolved = _unresolved_category(tx, categories)
        if unresolved == "missing":
            unclassified += 1
        elif unresolved == "legacy":
            legacy_categories += 1
            if tx.classification_source in _LEGACY_INFERRED and not tx.splits:
                tx.needs_review = True
                if not any(
                    review.status == ReviewStatus.OPEN and review.reason in _CLASSIFICATION_REVIEWS
                    for review in tx.reviews
                ):
                    db.add(TransactionReview(
                        transaction=tx, status=ReviewStatus.OPEN, reason="ambiguous_classification",
                        details={"classification_source": tx.classification_source},
                    ))
    return {
        "reviewed": result.get("reviewed", 0),
        "changed": result.get("changed", 0),
        "student_refined": result.get("student_refined", 0),
        "model_predictions": result.get("model_predictions", 0),
        "learned": result.get("learned", 0),
        "new_subcategories": len(categories.keys() - existing),
        "unclassified": unclassified,
        "legacy_categories": legacy_categories,
    }
