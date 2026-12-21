from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from ..models import Institution, TransactionStatus, TransactionType


def decimal_text(value: Decimal | None) -> str | None:
    return format(value, "f") if value is not None else None


@dataclass(slots=True)
class NormalizedTransaction:
    institution: Institution
    format_key: str
    account_external_id: str
    account_name: str
    source_uid: str
    posting_date: date
    amount: Decimal
    currency: str
    description: str
    status: TransactionStatus
    transaction_type: TransactionType
    transaction_date: datetime | None = None
    fee_amount: Decimal = Decimal("0")
    counterparty: str | None = None
    ultimate_creditor: str | None = None
    balance_after: Decimal | None = None
    metadata: dict[str, Any] = field(default_factory=dict)
    needs_review: bool = False

    @property
    def is_finalized(self) -> bool:
        return self.status == TransactionStatus.BOOKED

    @property
    def source_hash(self) -> str:
        canonical = json.dumps(self._canonical_dict(), sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    def _canonical_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["institution"] = self.institution.value
        data["status"] = self.status.value
        data["transaction_type"] = self.transaction_type.value
        data["posting_date"] = self.posting_date.isoformat()
        data["transaction_date"] = (
            self.transaction_date.isoformat() if self.transaction_date else None
        )
        data["amount"] = decimal_text(self.amount)
        data["fee_amount"] = decimal_text(self.fee_amount)
        data["balance_after"] = decimal_text(self.balance_after)
        return data

    def to_dict(self) -> dict[str, Any]:
        data = self._canonical_dict()
        data["source_hash"] = self.source_hash
        data["is_finalized"] = self.is_finalized
        return data

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> NormalizedTransaction:
        return cls(
            institution=Institution(value["institution"]),
            format_key=value["format_key"],
            account_external_id=value["account_external_id"],
            account_name=value["account_name"],
            source_uid=value["source_uid"],
            posting_date=date.fromisoformat(value["posting_date"]),
            amount=Decimal(value["amount"]),
            currency=value["currency"],
            description=value["description"],
            status=TransactionStatus(value["status"]),
            transaction_type=TransactionType(value["transaction_type"]),
            transaction_date=(
                datetime.fromisoformat(value["transaction_date"])
                if value.get("transaction_date")
                else None
            ),
            fee_amount=Decimal(value.get("fee_amount") or "0"),
            counterparty=value.get("counterparty"),
            ultimate_creditor=value.get("ultimate_creditor"),
            balance_after=(
                Decimal(value["balance_after"]) if value.get("balance_after") is not None else None
            ),
            metadata=value.get("metadata") or {},
            needs_review=bool(value.get("needs_review")),
        )


@dataclass(slots=True)
class CategoryHint:
    posting_date: date
    amount: Decimal
    description: str
    category_name: str
    row_number: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "posting_date": self.posting_date.isoformat(),
            "amount": decimal_text(self.amount),
            "description": self.description,
            "category_name": self.category_name,
            "row_number": self.row_number,
        }


@dataclass(slots=True)
class ParsedImport:
    format_key: str
    institution: Institution
    transactions: list[NormalizedTransaction] = field(default_factory=list)
    category_hints: list[CategoryHint] = field(default_factory=list)
    warnings: list[dict[str, Any]] = field(default_factory=list)
    reconciliation: dict[str, Any] = field(default_factory=dict)
