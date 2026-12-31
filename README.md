# Ledgerly

Ledgerly is a local-first personal finance application for consolidating
Sparkasse, Revolut, and PayPal activity. It provides an import review workflow,
exact-money accounting, transaction management, budgets, savings goals,
subscription detection, and interactive analytics without bank connections or
cloud synchronization.

Run your own copy on your computer. Each installation starts with an empty
ledger. The sample bank statements in the test suite are synthetic. Cash-flow
forecasts use EUR and the built-in merchant rules focus on German bank exports.
Other currencies are not converted into EUR.

## What is included

- Sparkasse CAMT.052.001.08 ZIP import, including extensionless XML members,
  balance controls, structured counterparties, transaction codes, and multiple
  remittance lines
- Optional Windows-1252 Sparkasse categorized CSV enrichment
- Revolut CSV import with completed, pending, and reverted status preservation
- PayPal CSV import with day-first dates, CET/CEST timestamps, gross/fee/net
  preservation, references, withdrawals, cashback, and processing activity
- Durable preview and explicit confirmation before an atomic database commit
- Source-scoped duplicate protection for overlapping weekly exports
- Candidate-only transfer, refund, and payment-processor matching; ambiguous
  records are never silently merged
- Responsive Overview, Transactions, Accounts, Analytics, Budgets,
  Subscriptions, Savings Goals, and Imports pages
- Explainable confidence-based categorization using user rules, merchant
  profiles, source evidence, transaction types, keywords, and prior corrections
- An impact-ranked merchant learning queue that updates matching history and
  future imports while preserving manual exceptions
- Hierarchical category drill-down with monthly trends, merchant breakdowns,
  classification quality, split transactions, and underlying evidence
- Personal spending groups for rent, groceries, eating out, travel, everyday
  transport, and the other major kinds of spending. Repeated evidence adds useful
  detail, including supermarket brands and campus dining locations.
- Cross-account transfer reconciliation, refund pairing, recurring-cost and
  installment clustering, merchant context, and transaction-level purchase notes
- A what-if savings planner with replacement costs and goal completion estimates
- SQLite today with portable SQLAlchemy models and Alembic migrations for a
  future PostgreSQL move

## Requirements

- Python 3.12 or newer
- [uv](https://docs.astral.sh/uv/)
- Node.js 24 or 26 LTS with npm

## Run locally

On Windows, double-click **Start Ledgerly.cmd** in the project folder after the
dependencies have been installed. It starts both local services and opens
Ledgerly in your default browser. Launcher logs are stored in `backend/data`.
Double-click **Stop Ledgerly.cmd** to shut down the desktop API, mobile sync and
web server. Closing the browser alone leaves the services running. Paired devices
are retained. If you started with custom ports, pass the same `-BackendPort` and
`-FrontendPort` options when stopping.

From the repository root:

```powershell
Set-Location backend
uv sync --frozen --extra dev
uv run --frozen python -m app
```

The API starts on `http://127.0.0.1:8000`. Alembic migrations and the default
category seed run automatically at startup. API documentation is available at
`http://127.0.0.1:8000/docs`.

In a second terminal:

```powershell
Set-Location frontend
npm ci
npm run dev
```

On macOS and Linux, use `cd backend` and `cd frontend` in separate terminals
in place of the two PowerShell directory changes.

Open `http://127.0.0.1:5173`. The Vite development server proxies `/api` to the
local FastAPI service.

## First import

1. Open **Imports**.
2. Add one or more weekly exports. A categorized Sparkasse CSV should be added
   together with its matching CAMT archive so it enriches those records.
3. Review counts, statuses, duplicate flags, warnings, and suggested links.
4. Confirm the batch. All records commit together, or none do.
5. Resolve ambiguous classifications and links from the review queue.

Pending, processing, failed, and reverted activity remains visible but is
excluded from finalized dashboard totals. Transfers between owned accounts are
also excluded from income and expenses.

## Financial insights

Open **Financial insights** to review a month, inspect the source transactions
behind a finding, or ask a question. The current month includes a six-month
outlook. Cash flow and closing balances use the Monthly Cash Flow calculations.
Each question is evaluated independently. The page keeps recent answers in
memory until you change months or leave the page.

Comparisons use up to six earlier closed months. Confirm coverage in Monthly
Cash Flow when possible. Activity near both ends of a month is an imperfect
proxy for complete records. Savings scenarios illustrate a 20% reduction in
repeated flexible spending. The cash stress test requires five covered months
and samples past income and living-cost fluctuations. It cannot predict new
expenses, exact payment timing or the probability of an overdraft.

The optional **Use local Qwen** checkbox uses a cached teacher model under
`backend/data/models/huggingface/hub` and requires CUDA. The worker loads
local safetensors in four-bit mode and exits after each response. It receives
the question and calculated statements, without the transaction evidence list.
Ledgerly checks the selected fact IDs and rejects numeric figures in generated
commentary. Check interpretations against the linked records. If the worker
is missing, busy or times out, the page uses local rule-based answers.

## Tests and checks

Backend:

```powershell
Set-Location backend
uv run ruff check app alembic tests
uv run pytest
```

Frontend:

```powershell
Set-Location frontend
npm test
npm run build
npm audit
```

Importer tests use anonymized fixtures. The supplied private exports are not
copied into this repository.

## Configuration

Defaults work without any environment file. For overrides, copy the root
`.env.example` to `backend/.env` and, if needed, `frontend/.env.example` to
`frontend/.env`. Keep both local. Browser variables are visible to the browser.

- `FINANCE_DATABASE_URL`: SQLite by default; accepts a SQLAlchemy database URL.
- `FINANCE_CORS_ORIGINS`: comma-separated local frontend origins.
- `FINANCE_PRESERVE_RAW_IMPORTS`: disabled by default.
- `FINANCE_RAW_IMPORT_DIRECTORY`: storage location used only when preservation
  is enabled.
- `VITE_API_BASE_URL`: optional browser API base; the development default is
  the same-origin `/api` proxy.

If raw preservation is enabled, use an encrypted, access-controlled disk.

### Forecasting variable living costs

Forecast settings previews unsaved category selections, manual amounts and
lookback changes locally. Compare the historical average with the current
projection and next month under these defaults. A saved monthly override can
change the latter. The current incomplete month is excluded from historical
averages. The comparison replays start-of-month averages on the same past
months, including occasional selected spending in the outcome and excluding
identified one-offs and commitments. It suggests a different window only after
four comparable months, at least two wins and a reduction in mean absolute
error of at least 5% and €1. Trying a window does not save it.

Open **Monthly cash flow → Net spending** to see expected spending by category,
the latest booking and the method used. The settings preview shows the selected
historical average. A manual monthly amount takes precedence and is reduced by
recorded living costs. Automatic forecasts add an estimate for the remaining
days to the amount already booked, even after an unusually expensive start.

A category is regular after positive net spending in two covered months.
A new routine can also qualify when the previous covered calendar month
and the current month both have spending across at least three distinct
days in total. Multiple charges on one date count as one day. After the
first third of the month, categories with at least three prior shopping
days use the observed pace alongside the historical estimate. This caps
the influence of an unusually large shopping day on the projection only.

The default estimate scales the historical average to the days left. The app
also tests recent weighting, smoothing, medians, weekday patterns, shopping
frequency and basket size, timing within the month, and a blend. It replays
earlier months in order using up to twelve months of history and the current
category assignments. The chosen lookback limits each forecast's training data.
Alternatives need at least four comparisons, consistent category improvements
and lower total error on earlier forecasts. The displayed range uses the
historical spread of absolute errors. It cannot guarantee a spending limit.

Import all accounts regularly. A month without bookings gets a full-month
forecast. A gap of at least seven days since the latest booking is treated as
potentially missing data and included in the projection. Shorter gaps are
treated as days without activity. Missing imports can affect the estimate.

### How categorization works on a new installation

Imports and **Run local classification** work without a trained checkpoint.
They use statement descriptions, structured merchant information, supported
merchant category codes (MCC), and confirmed payments. Set
`FINANCE_HOME_COUNTRY` to your two-letter country code (default `DE`) to
distinguish local transit from transport abroad. A trained local model can
refine supported categories. Coverage varies with statement detail and language.

Open **Categories → Category checks** to compare conflicting labels, follow a
payment link, or review possible subcategories. Apply saves a manual decision
for one payment. Keep dismisses that suggestion. An explicit rent or rental
deposit reference can correct the opposite merchant default. Manual choices
and split allocations remain protected.

For an unidentified merchant, two matching manual category choices on
different dates can categorize another payment with the same account,
currency, merchant identity and amount. With a consistent subcategory on
three separate dates and varying prices, the classifier can reuse it within
the observed price range. Conflicting choices block reuse.
Run classification again to reconsider earlier automatic matches.
Marketplace purchases need separate evidence such as an item title.
Choosing a merchant default explicitly is useful when amounts vary.

### Optional local merchant aliases

Use the category editor for ordinary corrections. To recognize an opaque
merchant code as a familiar name, create `backend/data/private-rules.json`
locally. For example, this synthetic alias recognizes a laundry service.

```json
{"aliases": {"0000 example laundry terminal": "laundromat"}, "household_stores": ["Example Home Store"]}
```

Use the exact lower-case merchant name before the first slash with accents
removed. Restart the backend after edits. Keep this file and all trained
models private. New installs use built-in rules and can learn from the
owner's corrections. Personal assignments and trained weights are not bundled.

## Data and backup

The default database is `backend/data/finance.db` with the launch commands
above. Existing installations should keep their original working directory
or point `FINANCE_DATABASE_URL` at their existing database before switching.
Stop the application before copying the SQLite database, or
use SQLite's online backup mechanism. Keep exports and backups out of Git.

See [Architecture](docs/ARCHITECTURE.md), [Import behavior](docs/IMPORTS.md),
and [Security and privacy](SECURITY.md) for the accounting and trust model.

## License

MIT

