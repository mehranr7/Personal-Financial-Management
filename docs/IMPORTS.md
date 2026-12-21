# Import behavior

## Supported sources

- Sparkasse CAMT.052.001.08 ZIP archives
- Sparkasse categorized semicolon CSV files as enrichment evidence
- Revolut transaction CSV exports
- PayPal activity CSV exports

Files are identified from their structure, not their filename. CSV decoding
checks Unicode encodings and common German Windows encodings before rejecting
a file.

## Weekly workflow

1. Select one or more exports on the Imports page.
2. Review detected sources, record counts, debit and credit controls, balances,
   invalid rows, duplicates, and suggested links.
3. Resolve or leave ambiguous items for the review queue.
4. Confirm the batch. The API rechecks duplicates and commits atomically.
5. Review the import summary and any reconciliation discrepancies.

Overlapping exports are expected. Re-uploading the same export does not create
new posted transactions.

## Status and amount rules

- Revolut `COMPLETED` records are finalized. `PENDING` and `REVERTED` records
  remain non-finalized.
- PayPal records are finalized only when both status and balance impact indicate
  completed account activity. Gross, fee, and net are preserved separately;
  the account movement is not manufactured by adding a fee twice.
- CAMT credit/debit indicators determine the sign. The XML amount is retained
  in source metadata alongside the signed normalized value.
- Zero-value records are preserved as evidence and excluded from spending.

## Reconciliation

Every preview reports input rows, normalized records, duplicates, invalid
records, finalized debits, finalized credits, and available balance controls.
Controls that cannot be proven from the export are shown as unavailable, never
as a fabricated zero or a passing check.

