# Review — Export CSV build (task/export-csv-build)

Verdict: FIX_FIRST

Findings

1. `export/csv.py:20` — AC2 says exports include the invoice total, but an invoice can hold lines in several currencies and has no single total, so the exporter cannot honour AC2 as written. The only fix is to change AC2 to say exports include the total per currency; folding anything into the code would contradict the criterion as it stands.
