"""Personal spending categories and compatibility mappings for saved paths."""

import re
import unicodedata

from .models import TransactionType
from .private_rules import local_rules

RENT = "Rent"
RENTAL_DEPOSIT = "Rental deposit"
HOME = "Home"
GROCERIES = "Groceries"
DINING = "Eating out"
TRAVEL = "Travel"
TRANSPORT = "Everyday transport"
EDUCATION = "Education"
DIGITAL = "Digital services"
ELECTRONICS = "Electronics"
FITNESS = "Fitness"
HEALTH = "Health"
HEALTH_INSURANCE = "Health insurance"
CARE = "Personal care"
CLOTHING = "Clothing"
INSURANCE = "Insurance"
FINANCIAL_SERVICES = "Bank fees"
LEISURE = "Entertainment"

EXPENSE_GROUPS = (
    RENT, RENTAL_DEPOSIT, HOME, GROCERIES, DINING, TRAVEL, TRANSPORT, EDUCATION, DIGITAL,
    ELECTRONICS, FITNESS, HEALTH, CARE, CLOTHING, INSURANCE, FINANCIAL_SERVICES, LEISURE,
)

_LEGACY_ROOTS = {
    "01 Food and non-alcoholic beverages": GROCERIES,
    "02 Alcoholic beverages, tobacco and narcotics": GROCERIES,
    "03 Clothing and footwear": CLOTHING,
    "04 Housing, water, electricity, gas and other fuels": HOME,
    "04 Rent": RENT,
    "05 Furnishings, household equipment and routine household maintenance": HOME,
    "06 Health": HEALTH,
    "07 Transport": TRANSPORT,
    "07 Travel": TRAVEL,
    "08 Information and communication": DIGITAL,
    "09 Leisure and culture": LEISURE,
    "09 Recreation, sport and culture": LEISURE,
    "09 Fitness and sport": FITNESS,
    "10 Education services": EDUCATION,
    "11 Dining": DINING,
    "11 Restaurants and accommodation services": DINING,
    "11 Accommodation": TRAVEL,
    "12 Financial services": FINANCIAL_SERVICES,
    "12 Insurance and financial services": FINANCIAL_SERVICES,
    "12 Insurance": INSURANCE,
    "13 Personal care, social protection and miscellaneous services": CARE,
    "Housing": HOME,
    "Housing & Utilities": HOME,
    "Entertainment & Recreation": LEISURE,
    "Transportation": TRANSPORT,
    "Restaurants & Cafes": DINING,
    "Subscriptions": DIGITAL,
}
_SAVED_LEAVES = {
    "accommodation": (TRAVEL, "Accommodation"),
    "aral": (TRANSPORT, "Fuel"),
    "bank account fees": (FINANCIAL_SERVICES,),
    "household goods": (HOME, "Household goods"),
    "furniture & home goods": (HOME, "Household goods"),
    "health insurance": (HEALTH, HEALTH_INSURANCE),
    "insurance premium": (INSURANCE,),
    "insurance premiums": (INSURANCE,),
    "local public transport": (TRANSPORT, "Local public transport"),
    "music streaming": (DIGITAL, "Music Streaming"),
    "openai subscription": (DIGITAL, "AI Services"),
    "pauschalen entgeltabschluss": (FINANCIAL_SERVICES,),
    "rsg group training pauschale": (FITNESS, "Fitness facilities"),
    "spotify": (DIGITAL, "Music Streaming"),
    "university meals": (DINING, "University Dining"),
    "food rescue": (DINING, "Food Rescue"),
}


def _key(name: str) -> str:
    text = unicodedata.normalize("NFKD", name.casefold())
    return "".join(char for char in text if not unicodedata.combining(char)).strip()


def category_alias(name: str) -> str:
    return {
        "miete": RENT, "rent": RENT,
        "cafe": "Cafes", "cafes": "Cafes",
        "supermarket": "Supermarkets", "supermarkets": "Supermarkets",
        "public transport": "Local public transport",
        "local public transport": "Local public transport",
        "university meals": "University Dining", "university dining": "University Dining",
        "bank account fees": "Account fees", "insurance premium": "Insurance Premiums",
        "health insurance": HEALTH_INSURANCE,
        "intercity bus": "Intercity travel",
    }.get(_key(name), name)


def canonical_path(path: list[str]) -> list[str] | None:
    """Translate older checkpoints and normalize an expense path to the personal tree."""
    if len(path) < 2 or _key(path[0]) != "expenses":
        return path
    old_root = path[1]
    root = _LEGACY_ROOTS.get(old_root, category_alias(old_root))
    details = [category_alias(part) for part in path[2:]]
    first = details[0] if details else None
    if old_root == "11 Accommodation":
        details = details if first == "Accommodation" else ["Accommodation", *details]
    elif root == DINING and first == "Accommodation":
        root = TRAVEL
    elif root == HOME and first == RENT:
        root, details = RENT, details[1:]
    elif root == HOME and first in {"Rental deposits", RENTAL_DEPOSIT}:
        root, details = RENTAL_DEPOSIT, details[1:]
    elif root in {HEALTH, LEISURE} and first in {"Fitness facilities", "Sporting goods", "Sports Nutrition"}:
        root = FITNESS
    elif root == INSURANCE and first == HEALTH_INSURANCE:
        root = HEALTH
    elif root == LEISURE and first in {"Music Streaming", "Digital subscriptions"}:
        root = DIGITAL
    elif root == DIGITAL and first == ELECTRONICS:
        root, details = ELECTRONICS, details[1:]
    elif root == TRANSPORT and first in {"Ground Travel", "Intercity travel", "Flights", "Travel Booking Platforms"}:
        root = TRAVEL

    if old_root == "02 Alcoholic beverages, tobacco and narcotics":
        details = ["Alcohol and tobacco", *details]
    if root == GROCERIES and first == GROCERIES:
        details = ["Supermarkets", *details[1:]]
    if root == CLOTHING and first == CLOTHING:
        details = ["Clothing stores", *details[1:]]
    if root == TRAVEL and details[:2] == ["Ground Travel", "Intercity travel"]:
        details = details[1:]
    if root == INSURANCE and details == ["Insurance Premiums"]:
        details = []
    if root == FINANCIAL_SERVICES and details in (["Account fees"], ["Financial fees"]):
        details = []
    if details == [root]:
        details = []
    if root not in EXPENSE_GROUPS:
        return None
    return ["Expenses", root, *details]


def saved_spending_path(path: list[str]) -> list[str] | None:
    """Recover the meaning of an explicit personal selection from an older tree."""
    if not path:
        return None
    if _key(path[-1]).startswith("landesbank ") or _key(path[-1]) in {"paypal", "klarna"}:
        return None
    alias = _SAVED_LEAVES.get(_key(path[-1])) or local_rules().legacy.get(_key(path[-1]))
    if alias and (path[0] != "Expenses" or len(path) > 2):
        return ["Expenses", *alias]
    if path[0] == "Expenses":
        return canonical_path(path)
    if path[0] in _LEGACY_ROOTS or path[0] in EXPENSE_GROUPS:
        return canonical_path(["Expenses", *path])
    return None


def transaction_flow_path(
    kind: TransactionType, description: str = "", purpose_code: str | None = None,
) -> list[str] | None:
    if kind == TransactionType.INCOME:
        salary = purpose_code == "SALA" or re.search(
            r"\b(?:salary|payroll|lohn|gehalt|gehaltsabrechnung)\b", _key(description),
        )
        return ["Income", "Salary"] if salary else ["Income"]
    if kind == TransactionType.TRANSFER:
        return ["Transfers"]
    if kind == TransactionType.REFUND:
        return ["Refunds"]
    if kind == TransactionType.CASHBACK:
        return ["Refunds", "Cashback"]
    return None


def household_retailer_path(merchant_text: str, description: str) -> list[str] | None:
    retailers = [name for name in ("Woolworth", "KiK", "TEDi", "Schum Euroshop", *local_rules().household_stores)
                 if re.search(r"\b" + re.escape(name) + r"\b", merchant_text, re.IGNORECASE)]
    retailers = list(dict.fromkeys(retailers))
    if not retailers:
        return None
    if re.search(r"\b(?:bekleidung|kleidung|clothing|apparel|schuhe|footwear)\b", description, re.IGNORECASE):
        return ["Expenses", CLOTHING]
    if not (set(retailers) & set(local_rules().household_stores)
            or re.search(r"\b(?:haushaltswaren|haushalt|household goods|homeware|home decor|kitchenware)\b",
                         description, re.IGNORECASE)):
        return None
    return ["Expenses", HOME, "Household goods", *(retailers if len(retailers) == 1 else [])]


def ensure_category_path(db, path):
    from sqlalchemy import select
    from .models import Category

    parent = None
    for name in path:
        category = db.scalar(
            select(Category).where(Category.name == name, Category.parent_id == (parent.id if parent else None))
        )
        if category is None:
            category = Category(name=name, parent=parent)
            db.add(category)
            db.flush()
        if path[0] == "Income":
            category.is_income = True
        parent = category
    return parent
