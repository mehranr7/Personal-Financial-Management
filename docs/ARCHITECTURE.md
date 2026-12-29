# Architecture

See the [desktop and mobile roadmap](CROSS_PLATFORM.md) for the read-only companion prototype.

## Shape of the application

The application is a local web app with a React client and a FastAPI service.
The API owns all financial calculations and persistence. The browser never
reconstructs accounting totals from downloaded transaction rows.

```text
statement files -> format adapters -> normalized preview -> review/confirm
                                                    |
                                                    v
React client <-> JSON API <-> accounting services <-> SQLAlchemy <-> SQLite
```

SQLite is the default database for a single user. Tables use portable SQL
types, explicit foreign keys, and application-generated identifiers so the
same model can move to PostgreSQL without changing financial semantics.

## Explainable categorization

Categorization is local and evidence based. Transaction type is resolved before
spending category so transfers cannot become expenses and refunds can inherit a
previous purchase category. Merchant identities normalize statement noise while
preserving the original imported description.

Evidence is evaluated in this order: explicit user rule, saved merchant profile,
matched refund, source enrichment, transaction-type evidence, strong merchant or
description keywords, and consistent merchant history. Every result stores its
source, confidence, explanation, and supporting evidence. Scores of 90% or more
can be accepted automatically; weaker suggestions enter the review queue.

The active-learning queue ranks ambiguous merchants by total financial impact.
A confirmed merchant category updates matching non-manual history and becomes the
default for future imports. Manually categorized exceptions and transaction splits
are never overwritten by bulk learning or reclassification.

Known multi-category marketplaces are deliberately excluded from merchant-wide
defaults. Their purchases stay in item-level review and can carry a private user
note describing the order purpose. Merchant profiles provide context for recognizable
services without pretending that the statement contains receipt-level detail.

Reconciliation runs across confirmed batches, not only within one upload. Equal and
opposite movements between owned accounts are marked as internal transfers when the
bank evidence identifies a transfer. Exact merchant-and-amount refunds are paired with
their original purchase; both records remain auditable while their net spending impact
is zero.

Recurring-cost detection first groups by normalized identity, then clusters amounts.
This keeps parallel installment series from the same merchant separate. Rent is
normalized semantically even when each monthly bank description contains a different
month or timestamp. Savings scenarios use net finalized history and never count
transfers or fully refunded purchases as potential savings.

## Accounting invariants

- Money enters the domain as `Decimal` and is stored with fixed precision.
- The original signed amount, currency, status, description, identifiers, and
  source metadata are immutable import evidence.
- Pending, processing, failed, and reverted records remain visible but do not
  contribute to finalized totals.
- Transfers between owned accounts do not contribute to income or expenses.
- A payment processor and its funding transaction are linked, not collapsed.
- Refunds and cashback remain separate records. Reporting nets a confirmed
  refund against spending without deleting either side.
- Ambiguous duplicates, transfers, refunds, and classifications enter a review
  queue. Automated matching must not silently merge them.
- A confirmed import is committed in one database transaction. A failure rolls
  back the entire batch.

## Import boundary

Each adapter returns the same normalized record contract. Detection, parsing,
validation, duplicate checks, matching suggestions, and reconciliation happen
before confirmation. A batch preview is durable enough to survive a page
refresh and is revalidated when it is confirmed.

Stable institution identifiers are preferred for deduplication. When a source
does not provide one, the importer derives a source-scoped fingerprint from
fields that preserve genuine same-day repeated purchases as distinct whenever
the export contains distinguishing evidence.

## Trust boundary

The service binds to loopback by default and has no telemetry or bank API
connections. Raw source preservation is opt-in. Deployment on a shared network
requires an authenticating reverse proxy and TLS; those controls are outside
the local single-user MVP.

