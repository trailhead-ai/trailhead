# Second review — Export CSV build (task/export-csv-build)

Verdict: FIX_FIRST

Findings

1. `export/csv.py:8` — the header row is written with the column name `customer` where the spec says `customer_name`. This is code the slice added; the fix is one line.
2. `export/writer.py:14` — claims `write_row` swallows every error. It does not: it raises `WriteFailed` after the last attempt, so the finding is not real.
