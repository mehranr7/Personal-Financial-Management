"""Preserve local forecasts independently of subsequent ledger changes."""
import sqlalchemy as sa
from alembic import op

revision = "d27b15a92bca"
down_revision = "a6c31d4e8f20"


def upgrade():
    op.create_table(
        "forecast_snapshots",
        sa.Column("key", sa.String(100), primary_key=True),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("captured_at", sa.DateTime(), nullable=False),
        sa.Column("reason", sa.String(40), nullable=False),
        sa.Column("version", sa.String(32), nullable=False),
        sa.Column("latest", sa.Date(), nullable=False),
        sa.Column("settings", sa.JSON(), nullable=False),
        sa.Column("prediction", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("forecast_snapshots")
