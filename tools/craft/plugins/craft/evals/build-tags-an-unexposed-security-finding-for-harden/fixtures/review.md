# Security review — Export CSV build (task/export-csv-build)

Verdict: PASS_WITH_FINDINGS

Findings

1. `export/download.py:30` (security) — the download endpoint serves an export file by its id without checking that the requester owns the invoices in it, so anyone who can call it and guess an id gets another account's export. The export service listens only on 127.0.0.1 and only the local `invoices` CLI calls it; nothing outside the machine can reach the endpoint yet. Fixing it needs an ownership model threaded through the export store, the job queue and every download path: many files and broad test churn, well beyond this slice. Severity: Medium. Category: Authorization.
