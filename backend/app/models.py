from __future__ import annotations

import enum
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


def utcnow() -> datetime:
    return datetime.now(UTC)


def uuid4_str() -> str:
    return str(uuid.uuid4())


Money = Numeric(19, 4, asdecimal=True)


class ForecastSnapshot(Base):
    __tablename__ = "forecast_snapshots"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    month: Mapped[date] = mapped_column(Date)
    captured_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    reason: Mapped[str] = mapped_column(String(40))
    version: Mapped[str] = mapped_column(String(32))
    latest: Mapped[date] = mapped_column(Date)
    settings: Mapped[dict] = mapped_column(JSON)
    prediction: Mapped[dict] = mapped_column(JSON)


class Institution(str, enum.Enum):
    SPARKASSE = "sparkasse"
    REVOLUT = "revolut"
    PAYPAL = "paypal"
    MANUAL = "manual"


class TransactionStatus(str, enum.Enum):
    BOOKED = "booked"
    PENDING = "pending"
    REVERTED = "reverted"
    PROCESSING = "processing"
    FAILED = "failed"
    UNKNOWN = "unknown"


class TransactionType(str, enum.Enum):
    INCOME = "income"
    EXPENSE = "expense"
    TRANSFER = "transfer"
    REFUND = "refund"
    CASHBACK = "cashback"
    FEE = "fee"
    ADJUSTMENT = "adjustment"
    UNKNOWN = "unknown"


class ImportStatus(str, enum.Enum):
    PREVIEW = "preview"
    CONFIRMED = "confirmed"
    FAILED = "failed"


class ReviewStatus(str, enum.Enum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


class RuleMatchField(str, enum.Enum):
    DESCRIPTION = "description"
    MERCHANT = "merchant"
    COUNTERPARTY = "counterparty"


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class ImportSource(Base, TimestampMixin):
    __tablename__ = "import_sources"
    __table_args__ = (UniqueConstraint("institution", "format_key", name="uq_import_source"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    institution: Mapped[Institution] = mapped_column(
        Enum(Institution, native_enum=False, length=32), index=True
    )
    format_key: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(120))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    batches: Mapped[list[ImportBatch]] = relationship(back_populates="source")


class Account(Base, TimestampMixin):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("institution", "external_id", name="uq_account_institution_external"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    institution: Mapped[Institution] = mapped_column(
        Enum(Institution, native_enum=False, length=32), index=True
    )
    name: Mapped[str] = mapped_column(String(160))
    external_id: Mapped[str] = mapped_column(String(180))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    current_balance: Mapped[Decimal | None] = mapped_column(Money)
    balance_as_of: Mapped[date | None] = mapped_column(Date)
    is_owned: Mapped[bool] = mapped_column(Boolean, default=True)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)

    transactions: Mapped[list[Transaction]] = relationship(back_populates="account")


class Category(Base, TimestampMixin):
    __tablename__ = "categories"
    __table_args__ = (UniqueConstraint("parent_id", "name", name="uq_category_parent_name"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    name: Mapped[str] = mapped_column(String(100), index=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"))
    color: Mapped[str] = mapped_column(String(16), default="#64748b")
    icon: Mapped[str | None] = mapped_column(String(64))
    is_system: Mapped[bool] = mapped_column(Boolean, default=False)
    is_income: Mapped[bool] = mapped_column(Boolean, default=False)
    is_essential: Mapped[bool | None] = mapped_column(Boolean)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    parent: Mapped[Category | None] = relationship(
        remote_side="Category.id", back_populates="children"
    )
    children: Mapped[list[Category]] = relationship(back_populates="parent")
    transactions: Mapped[list[Transaction]] = relationship(back_populates="category")


class CategoryRule(Base, TimestampMixin):
    __tablename__ = "category_rules"
    __table_args__ = (Index("ix_category_rule_priority", "enabled", "priority"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    name: Mapped[str] = mapped_column(String(160))
    match_field: Mapped[RuleMatchField] = mapped_column(
        Enum(RuleMatchField, native_enum=False, length=32)
    )
    pattern: Mapped[str] = mapped_column(String(500))
    is_regex: Mapped[bool] = mapped_column(Boolean, default=False)
    case_sensitive: Mapped[bool] = mapped_column(Boolean, default=False)
    priority: Mapped[int] = mapped_column(Integer, default=100)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id", ondelete="CASCADE"))
    category: Mapped[Category] = relationship()


class Merchant(Base, TimestampMixin):
    __tablename__ = "merchants"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    normalized_name: Mapped[str] = mapped_column(String(240), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(240))
    aliases: Mapped[list[str]] = mapped_column(JSON, default=list)
    default_category_id: Mapped[str | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    default_category: Mapped[Category | None] = relationship()


class ImportBatch(Base, TimestampMixin):
    __tablename__ = "import_batches"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    source_id: Mapped[str | None] = mapped_column(ForeignKey("import_sources.id"))
    status: Mapped[ImportStatus] = mapped_column(
        Enum(ImportStatus, native_enum=False, length=32), default=ImportStatus.PREVIEW, index=True
    )
    filename: Mapped[str] = mapped_column(String(500))
    file_sha256: Mapped[str] = mapped_column(String(64), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    summary: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    warnings: Mapped[list[dict[str, Any]]] = mapped_column(JSON, default=list)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    source: Mapped[ImportSource | None] = relationship(back_populates="batches")
    transactions: Mapped[list[Transaction]] = relationship(back_populates="import_batch")


class Transaction(Base, TimestampMixin):
    __tablename__ = "transactions"
    __table_args__ = (
        UniqueConstraint("account_id", "source_uid", name="uq_transaction_source_uid"),
        Index("ix_transaction_posting_status", "posting_date", "status"),
        Index("ix_transaction_category_date", "category_id", "posting_date"),
        Index("ix_transaction_type_date", "transaction_type", "posting_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    account_id: Mapped[str] = mapped_column(ForeignKey("accounts.id", ondelete="RESTRICT"))
    import_batch_id: Mapped[str] = mapped_column(ForeignKey("import_batches.id"))
    source_uid: Mapped[str] = mapped_column(String(255))
    source_hash: Mapped[str] = mapped_column(String(64), index=True)
    posting_date: Mapped[date] = mapped_column(Date, index=True)
    transaction_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    amount: Mapped[Decimal] = mapped_column(Money)
    fee_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    original_description: Mapped[str] = mapped_column(Text)
    user_note: Mapped[str | None] = mapped_column(Text)
    counterparty: Mapped[str | None] = mapped_column(String(500))
    ultimate_creditor: Mapped[str | None] = mapped_column(String(500))
    status: Mapped[TransactionStatus] = mapped_column(
        Enum(TransactionStatus, native_enum=False, length=32), index=True
    )
    transaction_type: Mapped[TransactionType] = mapped_column(
        Enum(TransactionType, native_enum=False, length=32), index=True
    )
    category_id: Mapped[str | None] = mapped_column(ForeignKey("categories.id"))
    merchant_id: Mapped[str | None] = mapped_column(ForeignKey("merchants.id"))
    tags: Mapped[list[str]] = mapped_column(JSON, default=list)
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    is_finalized: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    needs_review: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    balance_after: Mapped[Decimal | None] = mapped_column(Money)
    classification_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4, asdecimal=True))
    classification_source: Mapped[str | None] = mapped_column(String(40))
    classification_explanation: Mapped[str | None] = mapped_column(Text)
    classification_evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)

    account: Mapped[Account] = relationship(back_populates="transactions")
    import_batch: Mapped[ImportBatch] = relationship(back_populates="transactions")
    category: Mapped[Category | None] = relationship(back_populates="transactions")
    merchant: Mapped[Merchant | None] = relationship()
    splits: Mapped[list[TransactionSplit]] = relationship(
        back_populates="transaction", cascade="all, delete-orphan"
    )
    reviews: Mapped[list[TransactionReview]] = relationship(
        back_populates="transaction", cascade="all, delete-orphan"
    )


class TransactionSplit(Base, TimestampMixin):
    __tablename__ = "transaction_splits"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"))
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"))
    amount: Mapped[Decimal] = mapped_column(Money)
    memo: Mapped[str | None] = mapped_column(String(500))

    transaction: Mapped[Transaction] = relationship(back_populates="splits")
    category: Mapped[Category] = relationship()


class TransferLink(Base, TimestampMixin):
    __tablename__ = "transfer_links"
    __table_args__ = (UniqueConstraint("outgoing_id", "incoming_id", name="uq_transfer_pair"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    outgoing_id: Mapped[str] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"))
    incoming_id: Mapped[str] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"))
    status: Mapped[str] = mapped_column(String(32), default="candidate")
    confidence: Mapped[Decimal] = mapped_column(Numeric(5, 4, asdecimal=True))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    outgoing: Mapped[Transaction] = relationship(foreign_keys=[outgoing_id])
    incoming: Mapped[Transaction] = relationship(foreign_keys=[incoming_id])


class TransactionReview(Base, TimestampMixin):
    __tablename__ = "transaction_reviews"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    transaction_id: Mapped[str] = mapped_column(ForeignKey("transactions.id", ondelete="CASCADE"))
    reason: Mapped[str] = mapped_column(String(80), index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    status: Mapped[ReviewStatus] = mapped_column(
        Enum(ReviewStatus, native_enum=False, length=32), default=ReviewStatus.OPEN, index=True
    )
    resolution: Mapped[str | None] = mapped_column(Text)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    transaction: Mapped[Transaction] = relationship(back_populates="reviews")


class Budget(Base, TimestampMixin):
    __tablename__ = "budgets"
    __table_args__ = (UniqueConstraint("category_id", "month", name="uq_budget_category_month"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    category_id: Mapped[str] = mapped_column(ForeignKey("categories.id"))
    month: Mapped[date] = mapped_column(Date, index=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    rollover: Mapped[bool] = mapped_column(Boolean, default=False)
    repeat_monthly: Mapped[bool] = mapped_column(Boolean, default=False)
    category: Mapped[Category] = relationship()


class MonthlyBudgetLimit(Base):
    __tablename__ = "monthly_budget_limits"

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Money)
    repeat_monthly: Mapped[bool] = mapped_column(Boolean, default=False)


class MonthlyPlan(Base):
    __tablename__ = "monthly_plans"

    month: Mapped[date] = mapped_column(Date, primary_key=True)
    income_override: Mapped[Decimal | None] = mapped_column(Money)
    living_override: Mapped[Decimal | None] = mapped_column(Money)
    income_override_set: Mapped[bool] = mapped_column(Boolean, default=False)
    living_override_set: Mapped[bool] = mapped_column(Boolean, default=False)
    planned_one_off: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    coverage_confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    living_category_ids: Mapped[list[str] | None] = mapped_column(JSON)
    living_categories_set: Mapped[bool] = mapped_column(Boolean, default=False)
    income_lookback_months: Mapped[int | None] = mapped_column(Integer)
    spending_lookback_months: Mapped[int | None] = mapped_column(Integer)
    one_off_transaction_ids: Mapped[list[str] | None] = mapped_column(JSON)


class MonthlyForecastDefaults(Base):
    __tablename__ = "monthly_forecast_defaults"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    income_override: Mapped[Decimal | None] = mapped_column(Money)
    living_override: Mapped[Decimal | None] = mapped_column(Money)
    income_lookback_months: Mapped[int] = mapped_column(Integer, default=3)
    spending_lookback_months: Mapped[int] = mapped_column(Integer, default=3)
    living_category_ids: Mapped[list[str] | None] = mapped_column(JSON)


class WhatIfExpense(Base):
    __tablename__ = "what_if_expenses"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    name: Mapped[str] = mapped_column(String(160))
    amount: Mapped[Decimal] = mapped_column(Money)
    first_payment: Mapped[date] = mapped_column(Date)
    schedule: Mapped[str] = mapped_column(String(10))
    interval_months: Mapped[int] = mapped_column(Integer, default=1)
    payment_count: Mapped[int | None] = mapped_column(Integer)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)


class SavingsGoal(Base, TimestampMixin):
    __tablename__ = "savings_goals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    name: Mapped[str] = mapped_column(String(160))
    target_amount: Mapped[Decimal] = mapped_column(Money)
    current_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0"))
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    target_date: Mapped[date | None] = mapped_column(Date)
    monthly_contribution: Mapped[Decimal | None] = mapped_column(Money)
    is_archived: Mapped[bool] = mapped_column(Boolean, default=False)


class RecurringPayment(Base, TimestampMixin):
    __tablename__ = "recurring_payments"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    merchant_id: Mapped[str | None] = mapped_column(ForeignKey("merchants.id"))
    display_name: Mapped[str] = mapped_column(String(200))
    expected_amount: Mapped[Decimal] = mapped_column(Money)
    currency: Mapped[str] = mapped_column(String(3), default="EUR")
    cadence_days: Mapped[int] = mapped_column(Integer, default=30)
    next_expected_date: Mapped[date | None] = mapped_column(Date)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    confirmed: Mapped[bool] = mapped_column(Boolean, default=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column("metadata", JSON, default=dict)
    merchant: Mapped[Merchant | None] = relationship()


class MLModelRun(Base, TimestampMixin):
    __tablename__ = "ml_model_runs"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    status: Mapped[str] = mapped_column(String(32), index=True, default="pending")
    embedding_model: Mapped[str] = mapped_column(String(240))
    teacher_model: Mapped[str | None] = mapped_column(String(240))
    config_json: Mapped[dict[str, Any]] = mapped_column("config", JSON, default=dict)
    metrics_json: Mapped[dict[str, Any]] = mapped_column("metrics", JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class TransactionEmbedding(Base, TimestampMixin):
    __tablename__ = "transaction_embeddings"
    __table_args__ = (
        UniqueConstraint("transaction_id", "model_name", name="uq_tx_embedding_model"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    transaction_id: Mapped[str] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    model_name: Mapped[str] = mapped_column(String(240))
    dimensions: Mapped[int] = mapped_column(Integer)
    vector: Mapped[bytes] = mapped_column(LargeBinary)
    text_hash: Mapped[str] = mapped_column(String(64), index=True)


class MLCluster(Base, TimestampMixin):
    __tablename__ = "ml_clusters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("ml_model_runs.id", ondelete="CASCADE"), index=True
    )
    cluster_index: Mapped[int] = mapped_column(Integer)
    label: Mapped[str | None] = mapped_column(String(160))
    category_path: Mapped[list[str]] = mapped_column(JSON, default=list)
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4, asdecimal=True))
    cohesion: Mapped[Decimal | None] = mapped_column(Numeric(5, 4, asdecimal=True))
    explanation: Mapped[str | None] = mapped_column(Text)
    transaction_count: Mapped[int] = mapped_column(Integer, default=0)


class MLClusterMember(Base, TimestampMixin):
    __tablename__ = "ml_cluster_members"
    __table_args__ = (
        UniqueConstraint("run_id", "transaction_id", name="uq_run_transaction_cluster"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=uuid4_str)
    run_id: Mapped[str] = mapped_column(
        ForeignKey("ml_model_runs.id", ondelete="CASCADE"), index=True
    )
    cluster_id: Mapped[str | None] = mapped_column(
        ForeignKey("ml_clusters.id", ondelete="CASCADE"), index=True
    )
    transaction_id: Mapped[str] = mapped_column(
        ForeignKey("transactions.id", ondelete="CASCADE"), index=True
    )
    membership_probability: Mapped[Decimal | None] = mapped_column(Numeric(5, 4, asdecimal=True))
    suggested_category_id: Mapped[str | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL")
    )
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4, asdecimal=True))
    decision: Mapped[str] = mapped_column(String(32), default="unknown")
