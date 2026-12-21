"""Store hypothetical expenses for monthly cash-flow comparisons."""

import sqlalchemy as sa
from alembic import op

revision = "a6c31d4e8f20"
down_revision = "f0bb278a19c4"


def upgrade() -> None:
    op.create_table(
        "what_if_expenses",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("amount", sa.Numeric(19, 4), nullable=False),
        sa.Column("first_payment", sa.Date(), nullable=False),
        sa.Column("schedule", sa.String(10), nullable=False),
        sa.Column("interval_months", sa.Integer(), nullable=False),
        sa.Column("payment_count", sa.Integer()),
        sa.Column("enabled", sa.Boolean(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("what_if_expenses")
