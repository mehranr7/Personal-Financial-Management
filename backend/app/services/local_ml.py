from __future__ import annotations

import hashlib
import json
import math
import os
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

import hdbscan
import numpy as np
import torch
from sentence_transformers import SentenceTransformer
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.preprocessing import StandardScaler
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session, selectinload
from torch import nn

from ..config import get_settings
from ..models import (
    Budget,
    Category,
    CategoryRule,
    Merchant,
    MLCluster,
    MLClusterMember,
    MLModelRun,
    Transaction,
    TransactionEmbedding,
    TransactionReview,
    TransactionSplit,
    TransactionType,
    utcnow,
)
from ..taxonomy import EXPENSE_GROUPS, GROCERIES, canonical_path
from .categorization import is_multi_category_merchant
from .purchase_evidence import detail_evidence_path, purchase_path, supports_detail

NOISE = re.compile(
    r"\b(?:datum|uhr|debitk\.?\d*|2030-12|zahl\.system|karten-zahlung|kartenza?hlung|"
    r"digitale karte|android|folg[e]?lastschrift|online-überweisung|echtzeit-überweisung)\b",
    re.IGNORECASE,
)
IDENTIFIERS = re.compile(
    r"\b(?=[A-Z0-9]{12,}\b)(?=[A-Z0-9]*\d)[A-Z0-9]+\b|"
    r"\b\d{6,}\b|\b[A-Z]*\d+[A-Z0-9]*\b",
    re.IGNORECASE,
)
DATE_TIME = re.compile(r"\b\d{1,4}[-.:/]\d{1,2}(?:[-.:/]\d{1,4})?(?:T\d{1,2}:\d{2})?\b")
SPACE = re.compile(r"\s+")
AMBIGUOUS_PLATFORMS = ("amazon", "ebay", "booking.com", "booking com", "temu")


@dataclass(slots=True)
class PreparedTransaction:
    transaction: Transaction
    text: str
    structured: list[float]


class MetricStudent(nn.Module):
    def __init__(self, embedding_dim: int, structured_dim: int, output_dim: int = 128):
        super().__init__()
        self.structured = nn.Sequential(
            nn.Linear(structured_dim, 64),
            nn.GELU(),
            nn.LayerNorm(64),
            nn.Linear(64, 32),
            nn.GELU(),
        )
        self.transaction = nn.Sequential(
            nn.Linear(embedding_dim + 32, 512),
            nn.GELU(),
            nn.Dropout(0.20),
            nn.Linear(512, 256),
            nn.GELU(),
            nn.Dropout(0.15),
            nn.Linear(256, output_dim),
        )
        self.category = nn.Sequential(
            nn.Linear(embedding_dim, 256),
            nn.GELU(),
            nn.Linear(256, output_dim),
        )

    def forward(self, text: torch.Tensor, structured: torch.Tensor) -> torch.Tensor:
        features = self.structured(structured)
        return nn.functional.normalize(self.transaction(torch.cat((text, features), dim=1)))

    def category_vectors(self, embeddings: torch.Tensor) -> torch.Tensor:
        return nn.functional.normalize(self.category(embeddings))


def normalize_transaction_text(transaction: Transaction) -> str:
    merchant = transaction.merchant.display_name if transaction.merchant else ""
    components = [
        merchant,
        transaction.counterparty or "",
        transaction.ultimate_creditor or "",
        transaction.original_description,
    ]
    text = " | ".join(
        component.strip() for component in components if component and component.strip()
    )
    text = DATE_TIME.sub(" ", text)
    text = IDENTIFIERS.sub(" ", text)
    text = NOISE.sub(" ", text)
    text = re.sub(r"[^\w&+./ -]", " ", text.casefold())
    text = SPACE.sub(" ", text).strip(" |-/")
    return text or "unknown bank transaction"


def _informative(text: str) -> bool:
    if text == "unknown bank transaction":
        return False
    tokens = {token for token in re.findall(r"[a-zäöüß]{3,}", text.casefold())}
    generic = {
        "payment",
        "purchase",
        "transaction",
        "current",
        "bank",
        "card",
        "transfer",
        "debit",
        "mastercard",
    }
    return bool(tokens - generic)


def _explicit_cluster_label(
    prepared: list[PreparedTransaction], member_indices: np.ndarray
) -> dict[str, Any] | None:
    """Return only labels directly supported by unambiguous text evidence."""
    texts = [prepared[int(index)].text.casefold() for index in member_indices]
    rules = [
        (("versicherung", "insurance"), ["Expenses", "Insurance", "Insurance Premiums"]),
        (("mensa",), ["Expenses", "Food & Dining", "University Dining"]),
        (("penny", "lidl", "aldi"), ["Expenses", "Food & Dining", "Groceries"]),
    ]
    for keywords, path in rules:
        if texts and all(any(keyword in text for keyword in keywords) for text in texts):
            return {
                "path": path,
                "confidence": 0.99,
                "explanation": "Explicit transaction text evidence",
            }
    return None


def _ambiguous_platform(text: str) -> bool:
    return any(platform in text.casefold() for platform in AMBIGUOUS_PLATFORMS)


def _explicit_transaction_path(item: PreparedTransaction) -> list[str] | None:
    return purchase_path(item.transaction)


def _has_purchase_evidence(item: PreparedTransaction, path: list[str]) -> bool:
    """Require independent evidence for the proposed division before auto-applying."""
    evidence = canonical_path(_explicit_transaction_path(item) or [])
    return bool(evidence and len(path) >= 2 and evidence[:2] == path[:2])


def _fallback_transaction_path(transaction: Transaction) -> list[str]:
    text = normalize_transaction_text(transaction)
    item = PreparedTransaction(transaction=transaction, text=text, structured=[])
    explicit = _explicit_transaction_path(item)
    if explicit:
        return explicit
    if _ambiguous_platform(text):
        return ["Expenses", "Shopping", "Marketplace Purchases"]
    if transaction.transaction_type == TransactionType.TRANSFER:
        return ["Money Movement", "Transfers", "Account Transfer"]
    if transaction.transaction_type == TransactionType.REFUND or "refund" in (
        transaction.tags or []
    ):
        return ["Money Movement", "Refunds", "Purchase Refund"]
    if transaction.transaction_type == TransactionType.CASHBACK:
        return ["Income", "Rewards", "Cashback"]
    if transaction.transaction_type == TransactionType.FEE:
        return ["Expenses", "Financial Fees", "Bank Fees"]
    if transaction.transaction_type == TransactionType.ADJUSTMENT:
        return ["Money Movement", "Adjustments", "Balance Adjustment"]
    metadata = transaction.raw_metadata or {}
    bank_code = str(metadata.get("bank_transaction_code", "")).casefold()
    description = transaction.original_description.casefold()
    if transaction.amount < 0 and (
        "bargeldauszahlung" in description or "cash withdrawal" in description
    ):
        return ["Expenses", "Cash", "ATM Withdrawal"]
    if transaction.amount < 0 and (
        "ccrd" in bank_code or "kartenzahlung" in description or "digitale karte" in description
    ):
        return ["Expenses", "Shopping", "Card Purchase - Merchant Not Provided"]
    if transaction.amount < 0 and (
        "überweisung" in description or "irct" in bank_code or "esct" in bank_code
    ):
        return ["Expenses", "Other Expenses", "Bank Transfer - Purpose Not Provided"]
    if transaction.amount > 0:
        return ["Income", "Other Income", "Unidentified Income"]
    return ["Expenses", "Other Expenses", "Unidentified Expense"]


def _structured_features(transaction: Transaction, merchant_counts: dict[str, int]) -> list[float]:
    amount = float(abs(transaction.amount + (transaction.fee_amount or Decimal("0"))))
    merchant_key = transaction.merchant_id or normalize_transaction_text(transaction)
    metadata = transaction.raw_metadata or {}
    bank_code = str(metadata.get("bank_transaction_code", "")).casefold()
    return [
        math.log1p(amount),
        1.0 if transaction.amount > 0 else 0.0,
        transaction.posting_date.day / 31.0,
        transaction.posting_date.weekday() / 6.0,
        1.0 if abs(amount - round(amount)) < 0.01 else 0.0,
        math.log1p(merchant_counts.get(merchant_key, 1)),
        1.0
        if "dd" in bank_code or "lastschrift" in transaction.original_description.casefold()
        else 0.0,
        1.0 if "ccrd" in bank_code or "card" in str(metadata.get("type", "")).casefold() else 0.0,
        1.0 if transaction.transaction_type == TransactionType.INCOME else 0.0,
        1.0 if transaction.transaction_type == TransactionType.FEE else 0.0,
    ]


def prepare_transactions(db: Session) -> list[PreparedTransaction]:
    transactions = db.scalars(
        select(Transaction)
        .options(selectinload(Transaction.merchant))
        .where(
            Transaction.is_finalized.is_(True),
            Transaction.transaction_type.not_in(
                {TransactionType.TRANSFER, TransactionType.ADJUSTMENT}
            ),
        )
        .order_by(Transaction.posting_date, Transaction.id)
    ).all()
    counts: dict[str, int] = defaultdict(int)
    for transaction in transactions:
        counts[transaction.merchant_id or normalize_transaction_text(transaction)] += 1
    return [
        PreparedTransaction(
            transaction=transaction,
            text=normalize_transaction_text(transaction),
            structured=_structured_features(transaction, counts),
        )
        for transaction in transactions
        if "fully_refunded" not in (transaction.tags or [])
        and "refund" not in (transaction.tags or [])
    ]


def _load_embedding_model(*, local_only: bool = False) -> SentenceTransformer:
    settings = get_settings()
    model_dir = settings.model_directory.resolve()
    model_dir.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HOME", str(model_dir / "huggingface"))
    device = "cuda" if torch.cuda.is_available() else "cpu"
    return SentenceTransformer(
        settings.embedding_model,
        revision=settings.embedding_model_revision,
        trust_remote_code=True,
        device=device,
        local_files_only=local_only,
    )


@lru_cache(maxsize=1)
def _load_import_student(checkpoint: Path):
    # Older local checkpoints use NumPy arrays for these three numeric fields.
    numeric_types = [np.ndarray, np.dtype, np.dtypes.Float32DType, np.dtypes.Float64DType]
    with torch.serialization.safe_globals([*numeric_types, np._core.multiarray._reconstruct]):
        data = torch.load(checkpoint, map_location="cpu", weights_only=True)
    student = MetricStudent(data["embedding_dim"], data["structured_dim"])
    student.load_state_dict(data["state_dict"])
    student.eval()
    encoder = _load_embedding_model(local_only=True)
    return data, student, encoder


def predict_import_details(
    checkpoint: Path, transactions: list[Transaction], merchant_counts: dict[str, int]
) -> list[tuple[list[str], float]]:
    data, student, encoder = _load_import_student(checkpoint)
    paths = [canonical_path(value.split(" > ")) for value in data["paths"]]
    known_paths = {tuple(path) for path in paths if path}
    refinable = {
        path[:length] for path in known_paths for length in range(2, len(path))
        if path[:length] in known_paths
    }
    anchors = [purchase_path(tx) or [] for tx in transactions]
    predictions: list[tuple[list[str], float]] = [(anchor, 0.0) for anchor in anchors]
    eligible = [index for index, anchor in enumerate(anchors) if tuple(anchor) in refinable]
    if not eligible:
        return predictions

    candidates = [transactions[index] for index in eligible]
    features = np.asarray([_structured_features(tx, merchant_counts) for tx in candidates])
    scaled = (features - np.asarray(data["scaler_mean"])) / np.asarray(data["scaler_scale"])
    embeddings = encoder.encode(
        [normalize_transaction_text(tx) for tx in candidates],
        batch_size=32, normalize_embeddings=True, show_progress_bar=False,
    )
    with torch.inference_mode():
        vectors = student(torch.as_tensor(embeddings), torch.tensor(scaled, dtype=torch.float32))
        category_vectors = student.category_vectors(torch.as_tensor(data["category_embeddings"]))
        logits = vectors @ category_vectors.T / 0.08
        for index, row in zip(eligible, logits, strict=True):
            anchor = anchors[index]
            options: dict[tuple[str, ...], float] = {}
            for path, score in zip(paths, row.tolist(), strict=True):
                if path and path[:len(anchor)] == anchor:
                    key = tuple(path)
                    options[key] = max(score, options.get(key, -math.inf))
            # The evidence path remains an explicit abstention class.
            scores = torch.softmax(torch.tensor(list(options.values())), dim=0)
            probability, winner = scores.max(dim=0)
            proposal = list(list(options)[winner.item()])
            if proposal == anchor or supports_detail(transactions[index], anchor, proposal):
                predictions[index] = (proposal, probability.item())
    return predictions


def _merchant_disjoint_holdout(
    labels: list[tuple[str, ...]], merchants: list[str | None], targets: set[tuple[str, ...]]
) -> set[str]:
    totals = Counter(labels)
    remaining = totals.copy()
    by_merchant = defaultdict(Counter)
    for label, merchant in zip(labels, merchants, strict=True):
        if merchant:
            by_merchant[merchant][label] += 1
    held_out: set[str] = set()
    for label in sorted(targets, key=lambda value: (totals[value], value)):
        if remaining[label] < totals[label]:
            continue
        candidates = [
            merchant for merchant, counts in by_merchant.items()
            if merchant not in held_out and counts[label]
            and all(remaining[path] - counts[path] >= min(2, totals[path] - 1) for path in targets)
        ]
        if candidates:
            target_size = max(1, totals[label] // 5)
            selected = min(candidates, key=lambda merchant: (abs(by_merchant[merchant][label] - target_size), merchant))
            held_out.add(selected)
            remaining.subtract(by_merchant[selected])
    return held_out


def train_spending_details(db: Session, *, merchant_disjoint: bool = False) -> MLModelRun:
    """Train and evaluate the import model without reassigning transactions."""
    settings = get_settings()
    run = MLModelRun(
        status="running", embedding_model=settings.embedding_model,
        config_json={"kind": "spending_details", "merchant_disjoint": merchant_disjoint}, started_at=utcnow(),
    )
    db.add(run)
    db.flush()
    candidates = []
    for item in prepare_transactions(db):
        tx = item.transaction
        if tx.splits or tx.classification_source in {"manual", "user_rule", "merchant_profile"}:
            continue
        anchor = purchase_path(tx)
        if anchor:
            candidates.append((item, anchor, detail_evidence_path(tx, anchor)))
    support = Counter(tuple(path) for _, _, path in candidates)
    refinable = {
        tuple(anchor) for _, anchor, path in candidates
        if len(path) > len(anchor) and support[tuple(path)] >= 3
    }
    labels = [tuple(path if support[tuple(path)] >= 3 else anchor) for _, anchor, path in candidates]
    train = []
    holdout = []
    if merchant_disjoint:
        merchants = [item.transaction.merchant_id for item, _, _ in candidates]
        counts = Counter(labels)
        targets = {label for label, (_, anchor, _) in zip(labels, candidates, strict=True)
                   if tuple(anchor) in refinable and counts[label] >= 2}
        held_out = _merchant_disjoint_holdout(labels, merchants, targets)
        for index, (label, merchant) in enumerate(zip(labels, merchants, strict=True)):
            if merchant not in held_out:
                train.append((index, list(label)))
            elif tuple(candidates[index][1]) in refinable:
                holdout.append((index, label))
    else:
        groups = defaultdict(list)
        for index, label in enumerate(labels):
            groups[label].append(index)
        for path, indices in groups.items():
            # Include parent-only bookings so false refinements are observable.
            holdout_count = (
                max(1, len(indices) // 5)
                if len(indices) >= 3 and tuple(candidates[indices[0]][1]) in refinable
                else 0
            )
            if holdout_count:
                holdout.extend((index, path) for index in indices[-holdout_count:])
            train.extend((index, list(path)) for index in indices[:len(indices) - holdout_count])
    if not holdout:
        raise ValueError("Not enough repeated bank evidence to evaluate a detail model.")
    encoder = _load_embedding_model(local_only=True)
    prepared = [item for item, _, _ in candidates]
    embeddings = _embeddings(db, prepared, encoder)
    if merchant_disjoint:
        training_transactions = (prepared[index].transaction for index, _ in train)
        merchant_counts = Counter(
            tx.merchant_id or normalize_transaction_text(tx)
            for tx in training_transactions
        )
        structure = [_structured_features(item.transaction, merchant_counts) for item in prepared]
    else:
        merchant_counts = Counter(
            tx.merchant_id for tx in db.scalars(select(Transaction).where(Transaction.is_finalized.is_(True)))
            if tx.merchant_id
        )
        structure = [item.structured for item in prepared]
    structured = np.asarray(structure, dtype=np.float32)
    torch.manual_seed(42)
    metrics, _ = _train_student(embeddings, structured, train, encoder, run.id)
    if not metrics["trained"]:
        raise ValueError(metrics["reason"])
    predicted = predict_import_details(
        Path(metrics["checkpoint"]), [prepared[index].transaction for index, _ in holdout], merchant_counts,
    )
    accepted = correct = correct_abstentions = 0
    for (index, expected), (path, confidence) in zip(holdout, predicted, strict=True):
        anchor = candidates[index][1]
        if len(path) <= len(anchor) or confidence < settings.ml_student_suggestion_threshold:
            correct_abstentions += expected == tuple(anchor)
            continue
        accepted += 1
        correct += tuple(path) == expected

    text_model = TfidfVectorizer(analyzer="char", ngram_range=(3, 5), sublinear_tf=True)
    training_vectors = text_model.fit_transform([prepared[index].text for index, _ in train])
    test_vectors = text_model.transform([prepared[index].text for index, _ in holdout])
    similarities = (test_vectors @ training_vectors.T).toarray()
    text_accepted = text_correct = text_correct_abstentions = 0
    for (index, expected), similarities_row in zip(holdout, similarities, strict=True):
        anchor = candidates[index][1]
        ranked = sorted(
            ((float(score), tuple(path)) for (_, path), score in zip(train, similarities_row, strict=True)
             if path[:len(anchor)] == anchor),
            reverse=True,
        )
        if len(ranked) < 2:
            text_correct_abstentions += expected == tuple(anchor)
            continue
        score, proposal = ranked[0]
        competitor = next((other for other, label in ranked if label != proposal), 0.0)
        if (len(proposal) > len(anchor) and ranked[1][1] == proposal and score >= 0.75
                and score - competitor >= 0.10 and supports_detail(prepared[index].transaction, anchor, list(proposal))):
            text_accepted += 1
            text_correct += proposal == expected
        else:
            text_correct_abstentions += expected == tuple(anchor)
    run.status = "completed" if not merchant_disjoint and accepted >= 3 and correct / accepted >= 0.9 else "evaluation_only"
    run.completed_at = utcnow()
    run.metrics_json = {"student": metrics, "detail_validation": {
        "held_out": len(holdout), "accepted": accepted, "correct": correct,
        "abstained": len(holdout) - accepted, "correct_abstentions": correct_abstentions,
        "parent_only": sum(path == tuple(candidates[index][1]) for index, path in holdout),
        "text_baseline": {
            "accepted": text_accepted, "correct": text_correct, "abstained": len(holdout) - text_accepted,
            "correct_abstentions": text_correct_abstentions,
        },
        "method": ("Held-out merchant IDs, with statement-derived labels" if merchant_disjoint
                   else "Latest bookings per statement-derived class, including repeated merchants"),
    }}
    db.flush()
    return run


def _embeddings(
    db: Session, prepared: list[PreparedTransaction], model: SentenceTransformer
) -> np.ndarray:
    model_name = get_settings().embedding_model
    vectors: list[np.ndarray | None] = [None] * len(prepared)
    missing_indices: list[int] = []
    for index, item in enumerate(prepared):
        digest = hashlib.sha256(item.text.encode("utf-8")).hexdigest()
        cached = db.scalar(
            select(TransactionEmbedding).where(
                TransactionEmbedding.transaction_id == item.transaction.id,
                TransactionEmbedding.model_name == model_name,
                TransactionEmbedding.text_hash == digest,
            )
        )
        if cached:
            vectors[index] = np.frombuffer(cached.vector, dtype=np.float32).copy()
        else:
            missing_indices.append(index)
    if missing_indices:
        encoded = model.encode(
            [prepared[index].text for index in missing_indices],
            batch_size=32,
            normalize_embeddings=True,
            show_progress_bar=True,
        ).astype(np.float32)
        for index, vector in zip(missing_indices, encoded, strict=True):
            vectors[index] = vector
            digest = hashlib.sha256(prepared[index].text.encode("utf-8")).hexdigest()
            db.add(
                TransactionEmbedding(
                    transaction_id=prepared[index].transaction.id,
                    model_name=model_name,
                    dimensions=len(vector),
                    vector=vector.tobytes(),
                    text_hash=digest,
                )
            )
        db.flush()
    return np.vstack([vector for vector in vectors if vector is not None])


def _cluster(
    embeddings: np.ndarray, prepared: list[PreparedTransaction]
) -> tuple[np.ndarray, np.ndarray]:
    eligible = np.array([index for index, item in enumerate(prepared) if _informative(item.text)])
    labels = np.full(len(embeddings), -1, dtype=np.int64)
    probabilities = np.zeros(len(embeddings), dtype=np.float32)
    if len(eligible) < 4:
        return labels, probabilities
    clusterer = hdbscan.HDBSCAN(
        min_cluster_size=2,
        min_samples=1,
        metric="euclidean",
        cluster_selection_method="eom",
        prediction_data=True,
    )
    eligible_labels = clusterer.fit_predict(embeddings[eligible])
    labels[eligible] = eligible_labels
    probabilities[eligible] = clusterer.probabilities_.astype(np.float32)
    # HDBSCAN correctly treats one-off merchants as density noise, but a named
    # merchant still contains useful semantic evidence. Give each informative
    # outlier a singleton cluster so the local teacher can label it.
    next_label = int(eligible_labels.max()) + 1 if len(eligible_labels) else 0
    for index in eligible:
        if labels[index] == -1:
            labels[index] = next_label
            probabilities[index] = 1.0
            next_label += 1
    return labels, probabilities


def _cluster_summaries(
    prepared: list[PreparedTransaction], labels: np.ndarray, embeddings: np.ndarray
) -> list[dict[str, Any]]:
    summaries: list[dict[str, Any]] = []
    for label in sorted(set(labels) - {-1}):
        indices = np.where(labels == label)[0]
        centroid = embeddings[indices].mean(axis=0)
        centroid /= max(np.linalg.norm(centroid), 1e-9)
        cohesion = float(np.mean(embeddings[indices] @ centroid))
        examples = []
        for index in indices[:10]:
            transaction = prepared[index].transaction
            examples.append(
                {
                    "text": prepared[index].text[:260],
                    "amount": float(transaction.amount),
                    "date": transaction.posting_date.isoformat(),
                    "type": transaction.transaction_type.value,
                }
            )
        summaries.append(
            {
                "cluster_index": int(label),
                "size": len(indices),
                "cohesion": round(cohesion, 4),
                "examples": examples,
            }
        )
    return summaries


def _extract_json(text: str) -> list[dict[str, Any]]:
    start, end = text.find("["), text.rfind("]")
    if start < 0 or end <= start:
        raise ValueError("Teacher did not return a JSON array")
    value = json.loads(text[start : end + 1])
    if not isinstance(value, list):
        raise ValueError("Teacher response must be a JSON array")
    return [item for item in value if isinstance(item, dict)]


def _teacher_labels(summaries: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    if not summaries:
        return {}
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig

    settings = get_settings()
    model_dir = settings.model_directory.resolve()
    os.environ.setdefault("HF_HOME", str(model_dir / "huggingface"))
    if not torch.cuda.is_available():
        raise RuntimeError("The local teacher requires CUDA for this configuration")
    quantization = BitsAndBytesConfig(
        load_in_4bit=True, bnb_4bit_compute_dtype=torch.float16, bnb_4bit_quant_type="nf4"
    )
    tokenizer = AutoTokenizer.from_pretrained(settings.teacher_model)
    teacher = AutoModelForCausalLM.from_pretrained(
        settings.teacher_model,
        device_map="auto",
        quantization_config=quantization,
        torch_dtype=torch.float16,
    )
    result: dict[int, dict[str, Any]] = {}
    known_paths: list[list[str]] = []
    broad_expense_categories = list(EXPENSE_GROUPS)
    for offset in range(0, len(summaries), 4):
        batch = summaries[offset : offset + 4]
        prompt = (
            "You label clusters of personal bank transactions. Data can be German or "
            "English and may be incomplete. Create a reusable hierarchical category path "
            "from broad to specific. Negative expenses must start with 'Expenses' and then "
            f"one of {broad_expense_categories}. Positive income must start with 'Income'. "
            "A division alone is valid when the purpose is clear but the detail is missing. "
            "Add reusable subcategories only when supported by the transaction text. Examples: "
            "['Expenses','Groceries','Supermarkets'], "
            "['Expenses','Digital services','Mobile Phone'], and "
            "['Expenses','Digital services','Music Streaming']. Reuse an existing "
            "path when appropriate. Never invent "
            "purchase details absent from the text. For ambiguous marketplace, card-only, "
            'or transfer-like data use ["Unknown"] and low confidence. Return only a JSON '
            "array. Each object must contain cluster_index (integer), path (array of 1-5 "
            "concise English category names), confidence (0-1), and explanation (at most 8 words). "
            f"Existing paths: {json.dumps(known_paths, ensure_ascii=False)}\n"
            f"Clusters: {json.dumps(batch, ensure_ascii=False)}"
        )
        messages = [{"role": "user", "content": prompt}]
        rendered = tokenizer.apply_chat_template(
            messages, tokenize=False, add_generation_prompt=True
        )
        inputs = tokenizer(rendered, return_tensors="pt").to(teacher.device)
        with torch.inference_mode():
            generated = teacher.generate(
                **inputs,
                max_new_tokens=350,
                do_sample=False,
                eos_token_id=tokenizer.eos_token_id,
                pad_token_id=tokenizer.eos_token_id,
            )
        response = tokenizer.decode(
            generated[0][inputs.input_ids.shape[1] :], skip_special_tokens=True
        )
        for item in _extract_json(response):
            cluster_index = int(item.get("cluster_index", -1))
            path = [str(part).strip()[:100] for part in item.get("path", []) if str(part).strip()]
            path = canonical_path(path) or ["Unknown"]
            confidence = max(0.0, min(1.0, float(item.get("confidence", 0))))
            if cluster_index >= 0 and path:
                result[cluster_index] = {
                    "path": path,
                    "confidence": confidence,
                    "explanation": str(item.get("explanation", ""))[:1000],
                }
                if path != ["Unknown"] and path not in known_paths:
                    known_paths.append(path)
    del teacher
    torch.cuda.empty_cache()
    return result


def _category_for_path(db: Session, path: list[str]) -> Category | None:
    path = canonical_path(path) or []
    if not path or _unknown_path(path):
        return None
    parent: Category | None = None
    for depth, name in enumerate(path):
        category = db.scalar(
            select(Category).where(
                Category.name == name, Category.parent_id == (parent.id if parent else None)
            )
        )
        if category is None:
            hue = int(hashlib.sha256(name.encode()).hexdigest()[:6], 16)
            color = f"#{hue:06x}"
            category = Category(
                name=name,
                parent=parent,
                color=color,
                is_system=False,
                sort_order=depth * 100,
                is_income=name.casefold() == "income",
            )
            db.add(category)
            db.flush()
        parent = category
    return parent


def _unknown_path(path: list[str]) -> bool:
    unknown_words = ("unknown", "unclassified", "ambiguous", "insufficient")
    return not path or any(part.casefold().startswith(unknown_words) for part in path)


def _direction_matches(path: list[str], transaction: Transaction) -> bool:
    root = path[0].casefold() if path else ""
    if root == "expenses":
        return transaction.amount < 0
    if root == "income":
        return transaction.amount > 0
    return False


def _train_student(
    embeddings: np.ndarray,
    structured: np.ndarray,
    assignments: list[tuple[int, list[str]]],
    model: SentenceTransformer,
    run_id: str,
) -> tuple[dict[str, Any], list[tuple[str, float]]]:
    paths = sorted({" > ".join(path) for _, path in assignments})
    if len(paths) < 2 or len(assignments) < 8:
        return {"trained": False, "reason": "Not enough high-confidence pseudo-labels"}, []
    path_index = {path: index for index, path in enumerate(paths)}
    rows = np.array([index for index, _ in assignments], dtype=np.int64)
    targets = torch.tensor(
        [path_index[" > ".join(path)] for _, path in assignments], dtype=torch.long
    )
    scaler = StandardScaler().fit(structured[rows])
    scaled = scaler.transform(structured).astype(np.float32)
    category_embeddings = model.encode(paths, normalize_embeddings=True).astype(np.float32)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    student = MetricStudent(embeddings.shape[1], structured.shape[1]).to(device)
    text_tensor = torch.tensor(embeddings[rows], device=device)
    structured_tensor = torch.tensor(scaled[rows], device=device)
    category_tensor = torch.tensor(category_embeddings, device=device)
    targets = targets.to(device)
    optimizer = torch.optim.AdamW(student.parameters(), lr=2e-3, weight_decay=1e-3)
    student.train()
    for _ in range(120):
        optimizer.zero_grad()
        transaction_vectors = student(text_tensor, structured_tensor)
        category_vectors = student.category_vectors(category_tensor)
        logits = transaction_vectors @ category_vectors.T / 0.08
        loss = nn.functional.cross_entropy(logits, targets, label_smoothing=0.05)
        loss.backward()
        optimizer.step()
    student.eval()
    with torch.inference_mode():
        logits = (
            student(text_tensor, structured_tensor) @ student.category_vectors(category_tensor).T
        )
        accuracy = float((logits.argmax(dim=1) == targets).float().mean().item())
        all_vectors = student(
            torch.tensor(embeddings, device=device),
            torch.tensor(scaled, device=device),
        )
        all_logits = all_vectors @ student.category_vectors(category_tensor).T / 0.08
        all_probabilities = nn.functional.softmax(all_logits, dim=1)
        best_probabilities, best_indices = all_probabilities.max(dim=1)
        predictions = [
            (paths[int(index)], float(probability))
            for index, probability in zip(
                best_indices.cpu().tolist(), best_probabilities.cpu().tolist(), strict=True
            )
        ]
    output = get_settings().model_directory.resolve() / "student"
    output.mkdir(parents=True, exist_ok=True)
    checkpoint = output / f"{run_id}.pt"
    torch.save(
        {
            "state_dict": student.state_dict(),
            "embedding_dim": embeddings.shape[1],
            "structured_dim": structured.shape[1],
            "paths": paths,
            "category_embeddings": torch.as_tensor(category_embeddings),
            "scaler_mean": torch.as_tensor(scaler.mean_),
            "scaler_scale": torch.as_tensor(scaler.scale_),
        },
        checkpoint,
    )
    return (
        {
            "trained": True,
            "pseudo_label_count": len(assignments),
            "category_count": len(paths),
            "training_accuracy": round(accuracy, 4),
            "checkpoint": str(checkpoint),
            "warning": (
                "Training accuracy uses pseudo-labels and is not a real-world accuracy estimate."
            ),
        },
        predictions,
    )


def reset_classification(db: Session) -> dict[str, int]:
    counts = {
        "transactions": db.query(Transaction).count(),
        "categories": db.query(Category).count(),
        "reviews": db.query(TransactionReview).count(),
    }
    db.execute(delete(MLClusterMember))
    db.execute(delete(MLCluster))
    db.execute(delete(TransactionEmbedding))
    db.execute(delete(MLModelRun))
    db.execute(delete(TransactionReview))
    db.execute(delete(TransactionSplit))
    db.execute(delete(Budget))
    db.execute(delete(CategoryRule))
    db.execute(update(Merchant).values(default_category_id=None))
    db.execute(
        update(Transaction).values(
            category_id=None,
            needs_review=Transaction.is_finalized,
            classification_confidence=None,
            classification_source="awaiting_local_ml",
            classification_explanation="Waiting for the local classification pipeline.",
            classification_evidence={},
        )
    )
    db.execute(delete(Category))
    db.add(Category(name="Uncategorized", color="#94a3b8", is_system=True, sort_order=10_000))
    db.flush()
    return counts


def _invalidate_previous_model_assignments(prepared: list[PreparedTransaction]) -> int:
    """Recheck prior model assignments without touching manual or split allocations."""
    model_sources = {
        "local_ml_best_available",
        "local_ml_consensus",
        "local_ml_fallback",
        "merchant_history",
        "merchant_keyword",
        "local_explicit_evidence",
    }
    cleared = 0
    for item in prepared:
        transaction = item.transaction
        if transaction.classification_source not in model_sources or transaction.splits:
            continue
        transaction.category = None
        transaction.classification_source = "awaiting_local_ml"
        transaction.classification_confidence = None
        transaction.classification_explanation = None
        transaction.classification_evidence = {}
        transaction.needs_review = True
        cleared += 1
    return cleared


def _refine_grocery_merchants(db: Session, prepared: list[PreparedTransaction]) -> int:
    """Split groceries by recognizable chains when multiple groups are supported."""
    groups: dict[str, list[Transaction]] = defaultdict(list)
    for item in prepared:
        transaction = item.transaction
        category = transaction.category
        if (
            not category
            or category.name != "Groceries"
            or not category.parent
            or category.parent.name != GROCERIES
            or transaction.classification_source != "local_explicit_evidence"
            or transaction.splits
        ):
            continue
        match = re.search(r"\b(aldi|edeka|lidl|rewe|penny|netto|kaufland)\b", item.text)
        if match:
            groups[match.group(1).upper()].append(transaction)
    supported = {name: rows for name, rows in groups.items() if len(rows) >= 2}
    if len(supported) < 2:
        return 0
    for name, rows in supported.items():
        path = ["Expenses", GROCERIES, "Supermarkets", name]
        category = _category_for_path(db, path)
        for transaction in rows:
            transaction.category = category
            transaction.classification_evidence = {
                **(transaction.classification_evidence or {}),
                "path": path,
            }
    return sum(map(len, supported.values()))


def run_pipeline(db: Session, use_teacher: bool = True) -> MLModelRun:
    from ..seed import seed_categories

    seed_categories(db)
    settings = get_settings()
    run = MLModelRun(
        status="running",
        embedding_model=settings.embedding_model,
        teacher_model=settings.teacher_model if use_teacher else None,
        config_json={
            "auto_apply_threshold": settings.ml_auto_apply_threshold,
            "suggestion_threshold": settings.ml_suggestion_threshold,
            "teacher_enabled": use_teacher,
        },
        started_at=datetime.now(UTC),
    )
    db.add(run)
    db.flush()
    try:
        prepared = prepare_transactions(db)
        if not prepared:
            raise RuntimeError("No eligible finalized transactions were found")
        embedding_model = _load_embedding_model()
        embeddings = _embeddings(db, prepared, embedding_model)
        structured = np.asarray([item.structured for item in prepared], dtype=np.float32)
        labels, probabilities = _cluster(embeddings, prepared)
        summaries = _cluster_summaries(prepared, labels, embeddings)
        teacher = _teacher_labels(summaries) if use_teacher else {}
        rechecked_count = _invalidate_previous_model_assignments(prepared) if use_teacher else 0
        summary_by_index = {item["cluster_index"]: item for item in summaries}
        cluster_models: dict[int, MLCluster] = {}
        category_by_cluster: dict[int, Category | None] = {}
        pseudo_assignments: list[tuple[int, list[str]]] = []

        for cluster_index in sorted(set(labels) - {-1}):
            teacher_item = teacher.get(
                int(cluster_index),
                {"path": ["Unknown"], "confidence": 0.0, "explanation": "Teacher was not used."},
            )
            summary = summary_by_index[int(cluster_index)]
            member_indices = np.where(labels == cluster_index)[0]
            teacher_item = _explicit_cluster_label(prepared, member_indices) or teacher_item
            path = teacher_item["path"]
            path = canonical_path(path) or ["Unknown"]
            teacher_item = {**teacher_item, "path": path}
            category_text = " > ".join(path)
            category_embedding = embedding_model.encode([category_text], normalize_embeddings=True)[
                0
            ]
            centroid = embeddings[member_indices].mean(axis=0)
            centroid /= max(np.linalg.norm(centroid), 1e-9)
            semantic_similarity = float(np.dot(centroid, category_embedding))
            semantic_score = max(0.0, min(1.0, (semantic_similarity + 0.1) / 0.8))
            confidence = (
                0.45 * float(teacher_item["confidence"])
                + 0.30 * float(summary["cohesion"])
                + 0.25 * semantic_score
            )
            member_indices = np.where(labels == cluster_index)[0]
            has_marketplace = any(
                is_multi_category_merchant(prepared[index].transaction.merchant)
                or _ambiguous_platform(prepared[index].text)
                for index in member_indices
            )
            safe_path = (
                not _unknown_path(path)
                and len(path) >= 2
                and path[0].casefold() not in {"other", "other expenses"}
                and not has_marketplace
            )
            category = _category_for_path(db, path) if safe_path else None
            cluster_model = MLCluster(
                run_id=run.id,
                cluster_index=int(cluster_index),
                label=path[-1] if path else None,
                category_path=path,
                confidence=Decimal(str(round(confidence, 4))),
                cohesion=Decimal(str(summary["cohesion"])),
                explanation=teacher_item["explanation"],
                transaction_count=int(summary["size"]),
            )
            db.add(cluster_model)
            db.flush()
            cluster_models[int(cluster_index)] = cluster_model
            category_by_cluster[int(cluster_index)] = category

            for index in member_indices:
                probability = float(probabilities[index])
                final_confidence = confidence * (0.65 + 0.35 * probability)
                direction_safe = _direction_matches(path, prepared[index].transaction)
                strong_consensus = (
                    int(summary["size"]) >= 2
                    and float(teacher_item["confidence"]) >= 0.90
                    and float(summary["cohesion"]) >= 0.90
                    and semantic_score >= 0.80
                )
                if (
                    safe_path
                    and direction_safe
                    and strong_consensus
                    and category
                    and _has_purchase_evidence(prepared[index], path)
                    and prepared[index].transaction.classification_source != "manual"
                    and not prepared[index].transaction.splits
                    and final_confidence >= settings.ml_auto_apply_threshold
                ):
                    decision = "auto_applied"
                    prepared[index].transaction.category = category
                    prepared[index].transaction.needs_review = False
                    prepared[index].transaction.classification_source = "local_ml_consensus"
                    prepared[index].transaction.classification_confidence = Decimal(
                        str(round(final_confidence, 4))
                    )
                    prepared[index].transaction.classification_explanation = teacher_item[
                        "explanation"
                    ]
                    prepared[index].transaction.classification_evidence = {
                        "run_id": run.id,
                        "cluster_index": int(cluster_index),
                        "path": path,
                    }
                elif (
                    safe_path
                    and direction_safe
                    and category
                    and final_confidence >= settings.ml_suggestion_threshold
                ):
                    decision = "suggested"
                else:
                    decision = "unknown"
                db.add(
                    MLClusterMember(
                        run_id=run.id,
                        cluster_id=cluster_model.id,
                        transaction_id=prepared[index].transaction.id,
                        membership_probability=Decimal(str(round(probability, 4))),
                        suggested_category_id=category.id if category else None,
                        confidence=Decimal(str(round(final_confidence, 4))),
                        decision=decision,
                    )
                )

        for index in np.where(labels == -1)[0]:
            db.add(
                MLClusterMember(
                    run_id=run.id,
                    transaction_id=prepared[index].transaction.id,
                    membership_probability=Decimal("0"),
                    confidence=Decimal("0"),
                    decision="unknown",
                )
            )
        db.flush()
        members = {
            member.transaction_id: member
            for member in db.scalars(
                select(MLClusterMember).where(MLClusterMember.run_id == run.id)
            )
        }
        for index, item in enumerate(prepared):
            explicit_path = _explicit_transaction_path(item)
            if (
                explicit_path is None
                or item.transaction.classification_source in {"manual", "user_rule", "merchant_profile"}
                or item.transaction.splits
            ):
                continue
            category = _category_for_path(db, explicit_path)
            if category is None:
                continue
            member = members[item.transaction.id]
            member.suggested_category_id = category.id
            member.confidence = Decimal("0.99")
            member.decision = "auto_applied"
            item.transaction.category = category
            item.transaction.needs_review = False
            item.transaction.classification_source = "local_explicit_evidence"
            item.transaction.classification_confidence = Decimal("0.99")
            item.transaction.classification_explanation = "Explicit transaction text evidence"
            item.transaction.classification_evidence = {
                "run_id": run.id,
                "path": explicit_path,
            }
            pseudo_assignments.append((index, explicit_path))
        student_metrics, student_predictions = _train_student(
            embeddings, structured, pseudo_assignments, embedding_model, run.id
        )
        if student_predictions:
            db.flush()
            for index, (path_text, confidence) in enumerate(student_predictions):
                member = members[prepared[index].transaction.id]
                path = path_text.split(" > ")
                if (
                    member.decision == "unknown"
                    and _informative(prepared[index].text)
                    and not _unknown_path(path)
                    and len(path) >= 2
                    and not _ambiguous_platform(prepared[index].text)
                    and not is_multi_category_merchant(prepared[index].transaction.merchant)
                    and _direction_matches(path, prepared[index].transaction)
                    and confidence >= settings.ml_student_suggestion_threshold
                ):
                    category = _category_for_path(db, path)
                    if category:
                        member.suggested_category_id = category.id
                        member.confidence = Decimal(str(round(confidence, 4)))
                        member.decision = "student_suggested"

        db.flush()
        members = {
            member.transaction_id: member
            for member in db.scalars(
                select(MLClusterMember).where(MLClusterMember.run_id == run.id)
            )
        }
        refined_count = _refine_grocery_merchants(db, prepared)
        db.flush()
        all_transactions = db.scalars(
            select(Transaction).options(selectinload(Transaction.merchant))
        ).all()
        fallback_count = 0
        for transaction in all_transactions:
            if transaction.classification_source == "manual" or transaction.splits:
                continue
            if (
                transaction.category_id is not None
                and transaction.category
                and transaction.category.name != "Uncategorized"
            ):
                continue
            transaction.category = None
            transaction.classification_source = "unclassified"
            transaction.classification_confidence = None
            transaction.classification_explanation = (
                "Insufficient evidence to determine a category."
            )
            transaction.classification_evidence = {"run_id": run.id}
            transaction.needs_review = transaction.is_finalized
            member = members.get(transaction.id)
            if member and member.decision not in {"suggested", "student_suggested"}:
                member.suggested_category_id = None
                member.confidence = Decimal("0")
                member.decision = "unknown"
            fallback_count += 1
        uncategorized_count = sum(
            not transaction.splits
            and (transaction.category is None or transaction.category.name == "Uncategorized")
            for transaction in all_transactions
        )
        decision_counts = defaultdict(int)
        for member in db.scalars(select(MLClusterMember).where(MLClusterMember.run_id == run.id)):
            decision_counts[member.decision] += 1
        run.metrics_json = {
            "rechecked_model_assignments": rechecked_count,
            "refined_grocery_transactions": refined_count,
            "transaction_count": len(prepared),
            "cluster_count": len(summaries),
            "noise_count": int(np.sum(labels == -1)),
            "fallback_count": fallback_count,
            "coverage": {
                "total_transactions": len(all_transactions),
                "categorized_transactions": len(all_transactions) - uncategorized_count,
                "uncategorized_transactions": uncategorized_count,
            },
            "decisions": dict(decision_counts),
            "student": student_metrics,
            "validation": (
                "No ground-truth labels exist; confidence measures consensus, not proven accuracy."
            ),
        }
        run.status = "completed"
        run.completed_at = utcnow()
        db.flush()
        return run
    except Exception as error:
        run.status = "failed"
        run.error = str(error)[:4000]
        run.completed_at = utcnow()
        db.flush()
        raise
