"""classification evidence and merchant defaults

Revision ID: 7f2a91c3b5d8
Revises: 45e49c062d84
Create Date: 2026-11-12
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "7f2a91c3b5d8"
down_revision: str | None = "45e49c062d84"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("merchants") as batch_op:
        batch_op.add_column(sa.Column("default_category_id", sa.String(length=36)))
        batch_op.create_foreign_key(
            "fk_merchants_default_category",
            "categories",
            ["default_category_id"],
            ["id"],
            ondelete="SET NULL",
        )

    with op.batch_alter_table("transactions") as batch_op:
        batch_op.add_column(sa.Column("classification_confidence", sa.Numeric(5, 4)))
        batch_op.add_column(sa.Column("classification_source", sa.String(length=40)))
        batch_op.add_column(sa.Column("classification_explanation", sa.Text()))
        batch_op.add_column(
            sa.Column(
                "classification_evidence",
                sa.JSON(),
                nullable=False,
                server_default=sa.text("'{}'"),
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("transactions") as batch_op:
        batch_op.drop_column("classification_evidence")
        batch_op.drop_column("classification_explanation")
        batch_op.drop_column("classification_source")
        batch_op.drop_column("classification_confidence")

    with op.batch_alter_table("merchants") as batch_op:
        batch_op.drop_constraint("fk_merchants_default_category", type_="foreignkey")
        batch_op.drop_column("default_category_id")
