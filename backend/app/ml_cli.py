from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .config import get_settings
from .db import SessionLocal
from .main import migrate_database
from .models import MLModelRun


def main() -> None:
    os.environ.setdefault("HF_HOME", str(get_settings().model_directory.resolve() / "huggingface"))
    parser = argparse.ArgumentParser(description="Local transaction classification pipeline")
    subparsers = parser.add_subparsers(dest="command", required=True)
    subparsers.add_parser(
        "reset", help="Remove learned/manual classification while preserving raw transactions"
    )
    run_parser = subparsers.add_parser(
        "run", help="Run embedding, clustering, local teacher, and student training"
    )
    run_parser.add_argument("--without-teacher", action="store_true")
    details_parser = subparsers.add_parser(
        "train-spending-details", help="Train and validate the import detail model without changing category assignments"
    )
    details_parser.add_argument(
        "--merchant-disjoint", action="store_true", help="Hold out entire merchant IDs and keep the result for evaluation only"
    )
    enrich_parser = subparsers.add_parser(
        "enrich-camt", help="Restore CAMT party and merchant fields in existing transactions"
    )
    enrich_parser.add_argument("archive", type=Path)
    subparsers.add_parser("status", help="Show the latest model run")
    subparsers.add_parser(
        "apply-bank-evidence", help="Classify clear bank records without running ML"
    )
    subparsers.add_parser(
        "rebuild-taxonomy", help="Replace spending categories from bank and confirmed purchase evidence"
    )
    args = parser.parse_args()
    migrate_database()
    with SessionLocal.begin() as db:
        if args.command == "reset":
            from .services.local_ml import reset_classification

            print(json.dumps(reset_classification(db), indent=2))
        elif args.command == "apply-bank-evidence":
            from .seed import seed_categories
            from .services.reconciliation import reconcile_refunds
            from .services.spending_classifier import apply_bank_evidence

            seed_categories(db)
            result = apply_bank_evidence(db)
            db.flush()
            reconcile_refunds(db)
            print(json.dumps(result, indent=2))
        elif args.command == "run":
            from .services.local_ml import run_pipeline

            result = run_pipeline(db, use_teacher=not args.without_teacher)
            print(
                json.dumps(
                    {"id": result.id, "status": result.status, "metrics": result.metrics_json},
                    indent=2,
                )
            )
        elif args.command == "train-spending-details":
            from .services.local_ml import train_spending_details

            result = train_spending_details(db, merchant_disjoint=args.merchant_disjoint)
            print(json.dumps({"id": result.id, "status": result.status, "metrics": result.metrics_json}, indent=2))
        elif args.command == "rebuild-taxonomy":
            from .services.taxonomy_upgrade import rebuild_spending_taxonomy

            if get_settings().classification_mode != "local_ml":
                parser.error("rebuild-taxonomy requires local_ml classification mode")
            print(json.dumps(rebuild_spending_taxonomy(db), indent=2))
        elif args.command == "enrich-camt":
            from sqlalchemy import select

            from .importers import parse_file
            from .models import Transaction
            from .services.imports import _merchant_for

            archive = args.archive.resolve()
            parsed = parse_file(archive.name, archive.read_bytes())
            records = {record.source_uid: record for record in parsed.transactions}
            transactions = db.scalars(
                select(Transaction).where(Transaction.source_uid.in_(records))
            ).all()
            party_count = 0
            merchant_count = 0
            for transaction in transactions:
                record = records[transaction.source_uid]
                transaction.counterparty = record.counterparty
                transaction.ultimate_creditor = record.ultimate_creditor
                transaction.raw_metadata = record.metadata
                transaction.merchant = _merchant_for(db, record)
                party_count += int(bool(record.counterparty or record.ultimate_creditor))
                merchant_count += int(transaction.merchant is not None)
            print(
                json.dumps(
                    {
                        "archive_records": len(records),
                        "matched_transactions": len(transactions),
                        "with_party": party_count,
                        "with_merchant": merchant_count,
                    },
                    indent=2,
                )
            )
        else:
            latest = db.query(MLModelRun).order_by(MLModelRun.created_at.desc()).first()
            print(
                json.dumps(
                    {"status": "never_run"}
                    if latest is None
                    else {
                        "id": latest.id,
                        "status": latest.status,
                        "metrics": latest.metrics_json,
                        "error": latest.error,
                    },
                    indent=2,
                )
            )


if __name__ == "__main__":
    main()
