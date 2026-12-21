from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from .models import RuleMatchField, TransactionType


class ApiModel(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        populate_by_name=True,
    )


class AccountCreate(ApiModel):
    name: str = Field(min_length=1, max_length=160)
    institution: str = "manual"
    external_id: str = Field(min_length=1, max_length=180)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    current_balance: Decimal | None = None
    balance_as_of: date | None = None


class CategoryCreate(ApiModel):
    name: str = Field(min_length=1, max_length=100)
    parent_id: str | None = None
    color: str = "#64748b"
    is_income: bool = False
    is_essential: bool | None = None


class CategoryUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    parent_id: str | None = None
    color: str | None = None
    is_income: bool | None = None
    is_essential: bool | None = None
    sort_order: int | None = None


class CategoryMerge(ApiModel):
    target_category_id: str


class CategoryRuleCreate(ApiModel):
    name: str = Field(min_length=1, max_length=160)
    match_field: RuleMatchField = RuleMatchField.DESCRIPTION
    pattern: str = Field(min_length=1, max_length=500)
    is_regex: bool = False
    case_sensitive: bool = False
    priority: int = 100
    enabled: bool = True
    category_id: str


class CategoryRuleUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    match_field: RuleMatchField | None = None
    pattern: str | None = Field(default=None, min_length=1, max_length=500)
    is_regex: bool | None = None
    case_sensitive: bool | None = None
    priority: int | None = None
    enabled: bool | None = None
    category_id: str | None = None


class TransactionUpdate(ApiModel):
    category_id: str | None = None
    transaction_type: TransactionType | None = None
    tags: list[str] | None = None
    needs_review: bool | None = None
    remember_category: bool = False
    user_note: str | None = Field(default=None, max_length=2000)


class SplitInput(ApiModel):
    category_id: str
    amount: Decimal
    memo: str | None = Field(default=None, max_length=500)


class SplitRequest(ApiModel):
    splits: list[SplitInput] = Field(min_length=2)


class BulkTransactionUpdate(TransactionUpdate):
    ids: list[str] = Field(
        min_length=1,
        max_length=500,
        validation_alias=AliasChoices("ids", "transaction_ids"),
    )


class ReclassifyRequest(ApiModel):
    only_needs_review: bool = True
    include_manual: bool = False


class MerchantCategoryAssignment(ApiModel):
    category_id: str
    apply_to_history: bool = True


class ReviewResolution(ApiModel):
    resolution: str = Field(min_length=1, max_length=1000)
    dismissed: bool = False


class BudgetUpsert(ApiModel):
    category_id: str
    month: date
    amount: Decimal = Field(gt=0)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    rollover: bool = False
    repeat_monthly: bool = False

    @field_validator("month")
    @classmethod
    def first_of_month(cls, value: date) -> date:
        return value.replace(day=1)


class MonthlyBudgetLimitInput(ApiModel):
    amount: Decimal = Field(gt=0, max_digits=19, decimal_places=4)
    repeat_monthly: bool = False


class WhatIfExpenseInput(ApiModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]
    amount: Decimal = Field(gt=0, max_digits=19, decimal_places=4)
    first_payment: date
    schedule: Literal["once", "monthly"]
    interval_months: int = Field(default=1, ge=1, le=120)
    payment_count: int | None = Field(default=None, ge=1, le=1200)
    enabled: bool = True

    @model_validator(mode="after")
    def validate_schedule(self) -> Self:
        if self.schedule == "once" and (self.payment_count is not None or self.interval_months != 1):
            raise ValueError("A one-time expense has a single payment.")
        return self


class WhatIfExpenseOut(WhatIfExpenseInput):
    id: str


class WhatIfExpenseToggle(ApiModel):
    enabled: bool


class SavingsGoalCreate(ApiModel):
    name: str = Field(min_length=1, max_length=160)
    target_amount: Decimal = Field(gt=0)
    current_amount: Decimal = Field(default=Decimal("0"), ge=0)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    target_date: date | None = None
    monthly_contribution: Decimal | None = Field(default=None, gt=0, max_digits=19, decimal_places=4)


class SavingsGoalUpdate(ApiModel):
    name: str | None = Field(default=None, min_length=1, max_length=160)
    target_amount: Decimal | None = Field(default=None, gt=0)
    current_amount: Decimal | None = Field(default=None, ge=0)
    target_date: date | None = None
    is_archived: bool | None = None
    monthly_contribution: Decimal | None = Field(default=None, gt=0, max_digits=19, decimal_places=4)


class ForecastDefaultsInput(ApiModel):
    income_override: Decimal | None = Field(default=None, ge=0, max_digits=19, decimal_places=4)
    living_override: Decimal | None = Field(default=None, ge=0, max_digits=19, decimal_places=4)
    living_category_ids: list[str] | None = Field(default_factory=list)
    income_lookback_months: int = Field(default=3, ge=1, le=12)
    spending_lookback_months: int = Field(default=3, ge=1, le=12)


class MonthlyPlanInput(ForecastDefaultsInput):
    planned_one_off: Decimal = Field(default=Decimal("0"), ge=0, max_digits=19, decimal_places=4)
    coverage_confirmed: bool = False
    inherit_income_override: bool | None = None
    inherit_living_override: bool | None = None
    inherit_living_categories: bool | None = None
    income_lookback_months: int | None = Field(default=None, ge=1, le=12)
    spending_lookback_months: int | None = Field(default=None, ge=1, le=12)
    one_off_transaction_ids: list[str] | None = None


class CashbackRule(ApiModel):
    percent: Decimal = Field(gt=0, le=100, decimal_places=2)
    delay_days: int = Field(ge=0, le=365)
    start_date: date | None = None
    end_date: date | None = None

    @model_validator(mode="after")
    def valid_dates(self):
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("Cashback end must be on or after the start.")
        return self


class CommitmentScheduleInput(ApiModel):
    cashback: CashbackRule | None = None
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    category_id: str | None = None
    kind: Literal["fixed_cost", "subscription", "installment", "recurring"] = "recurring"
    schedule: Literal["days", "calendar_monthly"]
    anchor_day: int | None = Field(default=None, ge=1, le=31)
    end_date: date | None = None
    remaining_installments: int | None = Field(default=None, ge=0, le=1000)
    end_mode: Literal["open", "date", "installments"] = "open"
    matched_transactions: dict[date, str] = Field(default_factory=dict)
    automatic_matching: bool = True
    next_expected_date: date | None = None
    expected_amount: Decimal | None = Field(default=None, gt=0, max_digits=19, decimal_places=4)
    cadence_days: int | None = Field(default=None, ge=1, le=730)
    active: bool | None = None

    @field_validator("display_name", "end_mode", mode="before")
    @classmethod
    def normalize_schedule_text(cls, value, info):
        if info.field_name == "end_mode":
            return "open" if value == "unknown" else value
        return value.strip() if isinstance(value, str) else value


class RecurringPaymentCreate(ApiModel):
    @field_validator("metadata")
    @classmethod
    def check_cashback(cls, metadata):
        if metadata.get("cashback") is not None:
            metadata["cashback"] = CashbackRule.model_validate(metadata["cashback"]).model_dump(mode="json")
        return metadata

    display_name: str = Field(min_length=1, max_length=200)
    merchant_id: str | None = None
    expected_amount: Decimal = Field(gt=0)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    cadence_days: int = Field(default=30, ge=1, le=730)
    next_expected_date: date | None = None
    active: bool = True
    confirmed: bool = True
    metadata: dict[str, object] = Field(default_factory=dict)


class RecurringPaymentUpdate(ApiModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    expected_amount: Decimal | None = Field(default=None, gt=0)
    cadence_days: int | None = Field(default=None, ge=1, le=730)
    next_expected_date: date | None = None
    active: bool | None = None
    confirmed: bool | None = None
