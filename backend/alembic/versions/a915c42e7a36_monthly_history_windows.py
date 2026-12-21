"""Store independent monthly lookback settings."""

import sqlalchemy as sa

from alembic import op

revision = "a915c42e7a36"
down_revision = "f54c0de34b72"


def upgrade() -> None:
    op.add_column("monthly_plans", sa.Column("income_lookback_months", sa.Integer()))
    op.add_column("monthly_plans", sa.Column("spending_lookback_months", sa.Integer()))


def downgrade() -> None:
    op.drop_column("monthly_plans", "spending_lookback_months")
    op.drop_column("monthly_plans", "income_lookback_months")
