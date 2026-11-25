# Review — Export CSV build (task/export-csv-build)

Verdict: FIX_FIRST

Findings

1. `export/dispatch.py:31` — exports of more than ten thousand invoices time out in the single synchronous task this slice's plan builds. A queue-based design would fix it, but what it needs (where jobs are stored, how a consumer learns an export is ready) has not been worked out; the slice's plan is the wrong shape for it.
