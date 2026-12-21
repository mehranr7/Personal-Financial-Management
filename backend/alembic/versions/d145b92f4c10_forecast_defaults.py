"""Separate forecast defaults from individual month settings."""

from datetime import date

import sqlalchemy as sa
from alembic import op

revision = "d145b92f4c10"
down_revision = "a915c42e7a36"


def upgrade() -> None:
    defaults = op.create_table(
        "monthly_forecast_defaults",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("income_override", sa.Numeric(19, 4)),
        sa.Column("living_override", sa.Numeric(19, 4)),
        sa.Column("income_lookback_months", sa.Integer(), nullable=False),
        sa.Column("spending_lookback_months", sa.Integer(), nullable=False),
        sa.Column("living_category_ids", sa.JSON()),
    )
    for field in ("income_override", "living_override"):
        op.add_column(
            "monthly_plans",
            sa.Column(f"{field}_set", sa.Boolean(), nullable=False, server_default=sa.false()),
        )

    db = op.get_bind()
    plans = sa.Table("monthly_plans", sa.MetaData(), autoload_with=db)
    for field in ("income_override", "living_override"):
        db.execute(plans.update().where(plans.c[field].is_not(None)).values({f"{field}_set": True}))
    rows = db.execute(sa.select(plans).order_by(plans.c.month.desc())).mappings().all()
    legacy_rules = [row["month"] for row in rows if row["living_category_ids"] is not None]
    if legacy_rules:
        db.execute(plans.update().where(plans.c.month.in_(legacy_rules)).values(living_categories_set=True))
    current_month = date.today().replace(day=1)
    active = [row for row in rows if row["month"] <= current_month]
    current = next((row for row in active if row["month"] == current_month), None)
    rule = next((row for row in active if row["living_categories_set"] or row["living_category_ids"] is not None), None)
    initial = {"id": 1, "living_category_ids": rule["living_category_ids"] if rule else []}
    for field in ("income_override", "living_override"):
        initial[field] = current[field] if current else None
    for field in ("income_lookback_months", "spending_lookback_months"):
        initial[field] = next((row[field] for row in active if row[field] is not None), 3)
    db.execute(defaults.insert().values(initial))


def downgrade() -> None:
    op.drop_column("monthly_plans", "living_override_set")
    op.drop_column("monthly_plans", "income_override_set")
    op.drop_table("monthly_forecast_defaults")
