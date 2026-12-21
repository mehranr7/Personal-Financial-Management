from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import get_settings
from .models import Category
from .taxonomy import EXPENSE_GROUPS, INSURANCE

DEFAULT_CATEGORIES = [
    ("Housing", "#8b5cf6", False, True),
    ("Groceries", "#22c55e", False, True),
    ("Restaurants & Cafes", "#f97316", False, False),
    ("Transportation", "#06b6d4", False, True),
    ("Travel", "#0ea5e9", False, False),
    ("Shopping", "#ec4899", False, False),
    ("Electronics", "#6366f1", False, False),
    ("Subscriptions", "#a855f7", False, False),
    ("Health & Fitness", "#14b8a6", False, True),
    ("Education", "#3b82f6", False, True),
    ("Entertainment", "#f43f5e", False, False),
    ("Insurance", "#64748b", False, True),
    ("Administrative Fees", "#78716c", False, True),
    ("Salary", "#16a34a", True, None),
    ("Other Income", "#84cc16", True, None),
    ("Uncategorized", "#94a3b8", False, None),
]

ADDITIONAL_CATEGORIES = [
    ("Food & Dining", "#16a34a", False, True, None),
    ("University Meals", "#65a30d", False, True, "Food & Dining"),
    ("Food Rescue", "#84cc16", False, True, "Food & Dining"),
    ("Rent", "#7c3aed", False, True, "Housing"),
    ("AI & Software", "#9333ea", False, False, "Subscriptions"),
    ("Online Travel Booking", "#0284c7", False, False, "Travel"),
    ("Furniture & Home Goods", "#db2777", False, False, "Shopping"),
]


def seed_categories(db: Session) -> None:
    if get_settings().classification_mode == "local_ml":
        uncategorized = db.scalar(select(Category).where(Category.name == "Uncategorized"))
        if uncategorized is None:
            db.add(Category(name="Uncategorized", color="#94a3b8", is_system=True))
            db.flush()
        expenses = db.scalar(
            select(Category).where(Category.name == "Expenses", Category.parent_id.is_(None))
        )
        if expenses is None:
            expenses = Category(name="Expenses", color="#64748b", is_system=True)
            db.add(expenses)
            db.flush()
        for index, name in enumerate(EXPENSE_GROUPS):
            if name == INSURANCE:
                continue  # Non-health insurance is created from evidence when needed.
            category = db.scalar(
                select(Category).where(Category.parent_id == expenses.id, Category.name == name)
            )
            if category is None:
                db.add(
                    Category(
                        name=name,
                        parent=expenses,
                        color="#64748b",
                        is_system=True,
                        sort_order=index,
                    )
                )
            else:
                category.is_system = True
                category.sort_order = index
        db.flush()
        return
    existing_categories = db.scalars(select(Category)).all()
    by_name = {category.name: category for category in existing_categories}
    for index, (name, color, is_income, is_essential) in enumerate(DEFAULT_CATEGORIES):
        if name not in by_name:
            category = Category(
                name=name,
                color=color,
                is_income=is_income,
                is_essential=is_essential,
                is_system=True,
                sort_order=index,
            )
            db.add(category)
            by_name[name] = category
    db.flush()
    for offset, (name, color, is_income, is_essential, parent_name) in enumerate(
        ADDITIONAL_CATEGORIES, start=len(DEFAULT_CATEGORIES)
    ):
        category = by_name.get(name)
        if category is None:
            category = Category(
                name=name,
                color=color,
                is_income=is_income,
                is_essential=is_essential,
                is_system=True,
                sort_order=offset,
            )
            db.add(category)
            by_name[name] = category
        if parent_name and category.parent_id is None:
            category.parent = by_name[parent_name]
    food_parent = by_name["Food & Dining"]
    for child_name in ("Groceries", "Restaurants & Cafes"):
        child = by_name[child_name]
        if child.parent_id is None:
            child.parent = food_parent
    db.flush()
