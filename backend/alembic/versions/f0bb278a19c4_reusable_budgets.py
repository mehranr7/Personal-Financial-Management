"""Support reusable category budgets and a separate overall monthly limit."""

import sqlalchemy as sa
from alembic import op

revision = "f0bb278a19c4"
down_revision = "d145b92f4c10"


def upgrade() -> None:
    op.add_column(
        "budgets",
        sa.Column("repeat_monthly", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_table(
        "monthly_budget_limits",
        sa.Column("month", sa.Date(), primary_key=True),
        sa.Column("amount", sa.Numeric(19, 4), nullable=False),
        sa.Column("repeat_monthly", sa.Boolean(), nullable=False),
    )
    op.add_column("savings_goals", sa.Column("monthly_contribution", sa.Numeric(19, 4)))


def downgrade() -> None:
    op.drop_column("savings_goals", "monthly_contribution")
    op.drop_table("monthly_budget_limits")
    op.drop_column("budgets", "repeat_monthly")
