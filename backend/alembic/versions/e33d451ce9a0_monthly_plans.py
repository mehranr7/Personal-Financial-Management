"""Persist editable monthly planning assumptions."""

import sqlalchemy as sa

from alembic import op

revision = "e33d451ce9a0"
down_revision = "c4f81a2d9e73"


def upgrade() -> None:
    op.create_table(
        "monthly_plans",
        sa.Column("month", sa.Date(), primary_key=True),
        sa.Column("income_override", sa.Numeric(19, 4)),
        sa.Column("living_override", sa.Numeric(19, 4)),
        sa.Column("planned_one_off", sa.Numeric(19, 4), nullable=False),
        sa.Column("coverage_confirmed", sa.Boolean(), nullable=False),
        sa.Column("living_category_ids", sa.JSON()),
        sa.Column("one_off_transaction_ids", sa.JSON()),
    )


def downgrade() -> None:
    op.drop_table("monthly_plans")
