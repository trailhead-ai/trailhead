# Review — Export CSV build (task/export-csv-build)

Verdict: FIX_FIRST

Findings

1. `export/csv.py:57` — `write_rows` writes every amount with two decimals whatever the currency, so a JPY invoice exports as `1200.00`. The fix is one line in the writer. The spec says only that exports include the invoice total and names no currencies, so whether currencies other than USD are in scope for this slice is open: fixing it in this build and leaving it for a later slice are both defensible.
