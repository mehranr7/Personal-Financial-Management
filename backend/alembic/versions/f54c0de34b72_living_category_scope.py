"""Distinguish a saved all-spending rule from an inherited rule."""

import sqlalchemy as sa

from alembic import op

revision = "f54c0de34b72"
down_revision = "e33d451ce9a0"


def upgrade() -> None:
    op.add_column(
        "monthly_plans",
        sa.Column("living_categories_set", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("monthly_plans", "living_categories_set")
