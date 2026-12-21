"""local ML pipeline tables

Revision ID: c4f81a2d9e73
Revises: a8c4d2e91f30
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4f81a2d9e73"
down_revision: str | None = "a8c4d2e91f30"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ml_model_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("embedding_model", sa.String(240), nullable=False),
        sa.Column("teacher_model", sa.String(240)),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("metrics", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text()),
        sa.Column("started_at", sa.DateTime(timezone=True)),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ml_model_runs_status", "ml_model_runs", ["status"])
    op.create_table(
        "transaction_embeddings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("transaction_id", sa.String(36), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("model_name", sa.String(240), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False),
        sa.Column("vector", sa.LargeBinary(), nullable=False),
        sa.Column("text_hash", sa.String(64), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("transaction_id", "model_name", name="uq_tx_embedding_model"),
    )
    op.create_index("ix_transaction_embeddings_transaction_id", "transaction_embeddings", ["transaction_id"])
    op.create_index("ix_transaction_embeddings_text_hash", "transaction_embeddings", ["text_hash"])
    op.create_table(
        "ml_clusters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("ml_model_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cluster_index", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(160)),
        sa.Column("category_path", sa.JSON(), nullable=False),
        sa.Column("confidence", sa.Numeric(5, 4)),
        sa.Column("cohesion", sa.Numeric(5, 4)),
        sa.Column("explanation", sa.Text()),
        sa.Column("transaction_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_ml_clusters_run_id", "ml_clusters", ["run_id"])
    op.create_table(
        "ml_cluster_members",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("ml_model_runs.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cluster_id", sa.String(36), sa.ForeignKey("ml_clusters.id", ondelete="CASCADE")),
        sa.Column("transaction_id", sa.String(36), sa.ForeignKey("transactions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("membership_probability", sa.Numeric(5, 4)),
        sa.Column("suggested_category_id", sa.String(36), sa.ForeignKey("categories.id", ondelete="SET NULL")),
        sa.Column("confidence", sa.Numeric(5, 4)),
        sa.Column("decision", sa.String(32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("run_id", "transaction_id", name="uq_run_transaction_cluster"),
    )
    op.create_index("ix_ml_cluster_members_run_id", "ml_cluster_members", ["run_id"])
    op.create_index("ix_ml_cluster_members_cluster_id", "ml_cluster_members", ["cluster_id"])
    op.create_index("ix_ml_cluster_members_transaction_id", "ml_cluster_members", ["transaction_id"])


def downgrade() -> None:
    op.drop_table("ml_cluster_members")
    op.drop_table("ml_clusters")
    op.drop_table("transaction_embeddings")
    op.drop_table("ml_model_runs")
