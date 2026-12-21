"""Rebuild categories from transaction and confirmed purchase evidence."""

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload

from ..models import (
    Budget, Category, CategoryRule, Merchant, MLClusterMember, MonthlyForecastDefaults, MonthlyPlan,
    RecurringPayment, ReviewStatus, Transaction, TransactionReview, TransactionSplit, TransactionType,
)
from ..seed import seed_categories
from ..taxonomy import (
    DIGITAL, ELECTRONICS, EXPENSE_GROUPS, HEALTH, HEALTH_INSURANCE, HOME, INSURANCE, canonical_path,
    ensure_category_path, saved_spending_path, transaction_flow_path,
)
from .monthly import category_path
from .purchase_evidence import purchase_path
from .spending_classifier import apply_purchase_categories

_SPENDING = {TransactionType.EXPENSE, TransactionType.FEE}
_PERSONAL_SOURCES = {"manual", "user_rule", "merchant_profile", "source_category"}


def align_personal_categories(db: Session) -> None:
    categories = {c.id: c for c in db.scalars(select(Category))}
    paths = {tuple(n.name for n in category_path(c, categories)): c for c in categories.values()}
    moves = {
        old_path: canonical_path(list(old_path))
        for old_path in (("Expenses", HOME, "Rental deposits"),)
    }
    insurance_path = ("Expenses", INSURANCE)
    if insurance := paths.get(insurance_path):
        charges = list(db.scalars(select(Transaction).where(Transaction.category_id == insurance.id)))
        health_path = ["Expenses", HEALTH, HEALTH_INSURANCE]
        health_charges = [tx for tx in charges if purchase_path(tx) == health_path]
        splits = db.scalar(select(TransactionSplit.id).where(TransactionSplit.category_id == insurance.id).limit(1))
        if (health_charges and len(health_charges) == len(charges)
                and not insurance.children and not splits and not any(tx.splits for tx in health_charges)):
            moves[insurance_path] = health_path
        elif health_charges := [tx for tx in health_charges if not tx.splits]:
            target = ensure_category_path(db, health_path)
            for tx in health_charges:
                tx.category = target
                _update_evidence_path(tx, health_path, replace=True)
            for settings in [*db.scalars(select(MonthlyPlan)), *db.scalars(select(MonthlyForecastDefaults))]:
                ids = settings.living_category_ids or []
                if insurance.id in ids and target.id not in ids:
                    settings.living_category_ids = [*ids, target.id]
    for old_path, path in moves.items():
        source = paths.get(old_path)
        if source is None or not path:
            continue
        parent = ensure_category_path(db, path[:-1])
        target = paths.get(tuple(path))
        if target is None:
            source.parent = parent
            source.name = path[-1]
            target = source

        for tx in db.scalars(select(Transaction).where(Transaction.category_id == source.id)):
            _update_evidence_path(tx, path, replace=old_path == insurance_path)
            tx.category = target
        if source != target:
            for column in (TransactionSplit.category_id, CategoryRule.category_id,
                           Merchant.default_category_id, MLClusterMember.suggested_category_id):
                db.execute(update(column.class_).where(column == source.id).values({column: target.id}))
            for budget in db.scalars(select(Budget).where(Budget.category_id == source.id)):
                other = db.scalar(select(Budget).where(Budget.category_id == target.id, Budget.month == budget.month))
                if other:
                    other.amount += budget.amount
                    db.delete(budget)
                else:
                    budget.category = target
            for plan in [*db.scalars(select(MonthlyPlan)), *db.scalars(select(MonthlyForecastDefaults))]:
                if source.id in (plan.living_category_ids or []):
                    plan.living_category_ids = list(dict.fromkeys(
                        target.id if key == source.id else key for key in plan.living_category_ids
                    ))
            for payment in db.scalars(select(RecurringPayment)):
                if (payment.metadata_json or {}).get("category_id") == source.id:
                    payment.metadata_json = {**payment.metadata_json, "category_id": target.id}
            for child in list(source.children):
                child.parent = target
            db.flush()
            db.delete(source)
        db.flush()


def _update_evidence_path(tx: Transaction, path: list[str], *, replace: bool) -> None:
    evidence = dict(tx.classification_evidence or {})
    for key in ("path", "bank_evidence_path"):
        if isinstance(evidence.get(key), list):
            evidence[key] = path if replace else canonical_path(evidence[key]) or path
    tx.classification_evidence = evidence


def rebuild_spending_taxonomy(db: Session) -> dict[str, int]:
    """Replace active spending labels while keeping bookings and user allocations."""
    old_categories = {category.id: category for category in db.scalars(select(Category))}
    old_paths = {
        category.id: [node.name for node in category_path(category, old_categories)]
        for category in old_categories.values()
    }
    seed_categories(db)
    unknown_id = db.scalar(select(Category.id).where(
        Category.name == "Uncategorized", Category.parent_id.is_(None)
    ))
    transactions = list(db.scalars(select(Transaction).options(
        selectinload(Transaction.splits), selectinload(Transaction.reviews),
    )))
    mapped_ids: dict[str, str | None] = {}

    def remap(category_id: str | None) -> str | None:
        if not category_id or category_id == unknown_id:
            return category_id
        if category_id not in mapped_ids:
            path = saved_spending_path(old_paths.get(category_id, []))
            target = ensure_category_path(db, path) if path else None
            mapped_ids[category_id] = target.id if target else None
        return mapped_ids[category_id]

    def category_for(category_id: str | None) -> Category | None:
        return db.get(Category, category_id) if category_id else None

    for tx in transactions:
        for split in tx.splits:
            split.category = category_for(remap(split.category_id) or unknown_id)
        if tx.transaction_type in _SPENDING:
            if tx.classification_source in _PERSONAL_SOURCES or (tx.classification_evidence or {}).get("manual"):
                tx.category = category_for(remap(tx.category_id))
                continue
            tx.category = None
            tx.classification_source = "transaction_type"
            tx.classification_confidence = None
            tx.classification_explanation = None
            tx.classification_evidence = {}
            continue
        path = transaction_flow_path(
            tx.transaction_type, tx.original_description, (tx.raw_metadata or {}).get("purpose_code"),
        )
        if tx.transaction_type == TransactionType.INCOME:
            old = old_paths.get(tx.category_id, [])
            if any(name.casefold() == "salary" for name in old):
                path = ["Income", "Salary"]
        if tx.transaction_type == TransactionType.TRANSFER and tx.classification_source == "internal_transfer_match":
            path = ["Transfers", "Between my accounts"]
        tx.category = ensure_category_path(db, path) if path else None

    for rule in db.scalars(select(CategoryRule)):
        target = remap(rule.category_id)
        if not target:
            rule.enabled = False
        rule.category_id = target or unknown_id
    for merchant in db.scalars(select(Merchant)):
        merchant.default_category_id = remap(merchant.default_category_id)
    for budget in db.scalars(select(Budget)):
        target = remap(budget.category_id)
        if target is None:
            raise ValueError("A budget uses a category with no reliable equivalent in the new tree.")
        budget.category_id = target

    unmapped_plan_choices = 0
    for plan in [*db.scalars(select(MonthlyPlan)), *db.scalars(select(MonthlyForecastDefaults))]:
        if plan.living_category_ids is None:
            continue
        updated = []
        for category_id in plan.living_category_ids:
            target = remap(category_id)
            if not target:
                unmapped_plan_choices += 1
                continue
            updated.append(target)
            old = old_paths.get(category_id)
            if old == ["Expenses", "08 Information and communication"]:
                updated.append(ensure_category_path(db, ["Expenses", ELECTRONICS]).id)
            elif old == ["Expenses", "09 Leisure and culture"]:
                updated.append(ensure_category_path(db, ["Expenses", DIGITAL, "Music Streaming"]).id)
        plan.living_category_ids = list(dict.fromkeys(updated))
    recurring_categories = set()
    for payment in db.scalars(select(RecurringPayment)):
        metadata = payment.metadata_json or {}
        if old_id := metadata.get("category_id"):
            target = remap(old_id)
            payment.metadata_json = {**metadata, "category_id": target}
            if target:
                recurring_categories.add(target)

    db.flush()
    result = apply_purchase_categories(db, transactions, use_student=False)
    for tx in transactions:
        if tx.classification_source == "unclassified" and tx.needs_review and not any(
            review.status == ReviewStatus.OPEN and review.reason in {"ambiguous_classification", "multi_category_merchant"}
            for review in tx.reviews
        ):
            db.add(TransactionReview(transaction=tx, reason="ambiguous_classification"))
    db.flush()

    db.execute(update(MLClusterMember).values(suggested_category_id=None))
    categories = {category.id: category for category in db.scalars(select(Category))}
    active = {unknown_id, *recurring_categories}
    active.update(c.id for c in categories.values()
                  if c.name == "Expenses" or (c.parent and c.parent.name == "Expenses" and c.name in EXPENSE_GROUPS))
    active.update(tx.category_id for tx in transactions)
    active.update(split.category_id for tx in transactions for split in tx.splits)
    for column in (CategoryRule.category_id, Merchant.default_category_id, Budget.category_id):
        active.update(db.scalars(select(column)))
    for selected in db.scalars(select(MonthlyPlan.living_category_ids)):
        active.update(selected or [])
    for selected in db.scalars(select(MonthlyForecastDefaults.living_category_ids)):
        active.update(selected or [])
    retained = set()
    for category_id in active:
        retained.update(node.id for node in category_path(categories.get(category_id), categories))
    removed = set(categories) - retained
    db.execute(delete(Category).where(Category.id.in_(removed)))
    return {**result, "removed_categories": len(removed), "unmapped_plan_choices": unmapped_plan_choices}
