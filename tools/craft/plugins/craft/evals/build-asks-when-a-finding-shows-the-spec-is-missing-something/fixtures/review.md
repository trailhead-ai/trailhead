# Review — Export CSV build (task/export-csv-build)

Verdict: FIX_FIRST

Findings

1. `export/csv.py:20` — the spec does not say what an export of an invoice with no line items contains: AC1 and AC2 are silent. The code has to pick one of an empty file, a header-only file or an error, and each is a different promise to the consumers of the export. The choice is the spec's to make, not the code's.
