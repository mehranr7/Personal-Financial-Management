"""Second opinions only. Never train on a suggestion or change a saved choice here."""
import re
from collections import defaultdict

from sqlalchemy import select

from ..models import Category
from ..taxonomy import LEISURE, RENT, RENTAL_DEPOSIT
from .monthly import category_path, cash_effect
from .purchase_evidence import purchase_path
from .spending_classifier import _correction_key, _historical_spending


def _proposal(tx, current, history):
    evidence = purchase_path(tx)
    if current and evidence and current[1] != evidence[1]:
        return evidence, "The merchant or payment description points to a different category."
    if current == ["Expenses", RENT] and re.match(r"\s*kaution\b", tx.original_description or "", re.I):
        return ["Expenses", RENTAL_DEPOSIT], "The reference starts with Kaution. Check whether this was a deposit."
    if len(current) == 2 and evidence and len(evidence) > len(current) and evidence[:len(current)] == current:
        return evidence, "The payment description suggests a more specific category."
    if len(history) == 1:
        known = list(next(iter(history)))
        if known and (not current or (len(known) > len(current) and known[:len(current)] == current)):
            return known, "Manual choices for this merchant and account agree. Check the purpose of this payment."
    if current and current != ["Expenses", LEISURE]:
        return None
    identity = (tx.ultimate_creditor or tx.counterparty or tx.original_description or "").split("/")[0]
    if re.search(r"\b(?:exhibitions?|ausstellung|museum)\b", identity, re.I):
        return ["Expenses", LEISURE, "Museums and exhibitions"], "A venue name suggests an exhibition or museum."
    if re.search(r"\b(?:club|live music|disco)\b", identity, re.I):
        return ["Expenses", LEISURE, "Nightlife"], "The name suggests a venue. Check the purchase before applying."
    if re.search(r"\b(?:tickets?|ticketing|posttick|ticketshop)\b", identity, re.I):
        return ["Expenses", LEISURE, "Event Tickets"], "This may be a ticket purchase. Check the event first."
    return None


def category_reviews(db):
    categories = {c.id: c for c in db.scalars(select(Category))}
    rows = [t for t in _historical_spending(db) if not t.splits and "fully_refunded" not in (t.tags or [])]
    paths = {t.id: [c.name for c in category_path(t.category, categories)] for t in rows}
    histories = defaultdict(set)
    for tx in rows:
        if (tx.classification_source == "manual" or (tx.classification_evidence or {}).get("manual")) and (key := _correction_key(tx)):
            histories[key].add(tuple(paths[tx.id]))
    result = []
    for tx in rows:
        current = paths[tx.id]
        if current and (current[0] != "Expenses" or len(current) < 2):
            continue
        meta = tx.classification_evidence or {}
        if not current and (meta.get("manual") or tx.user_note or tx.classification_source == "multi_category_review"):
            continue
        proposal = _proposal(tx, current, histories.get(_correction_key(tx), set()))
        if not proposal:
            continue
        path, reason = proposal
        if len(path) < 2 or path[0] != "Expenses" or meta.get("dismissed_path") == path:
            continue
        result.append({
            "id": tx.id, "date": tx.posting_date.isoformat(), "currency": tx.currency,
            "amount": str(abs(cash_effect(tx))), "merchant": tx.merchant.display_name if tx.merchant else tx.original_description,
            "current": current[1:], "suggested": path[1:], "reason": reason,
            "manual": bool(meta.get("manual") or tx.classification_source == "manual"),
        })
    return sorted(result, key=lambda x: (x["currency"], -float(x["amount"]), x["id"]))
