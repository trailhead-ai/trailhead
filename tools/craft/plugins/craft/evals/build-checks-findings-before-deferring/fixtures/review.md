# Review — Export CSV build (task/export-csv-build)

Verdict: FIX_FIRST

Findings

1. `export/writer.py:17` — the CSV writer has no retry when a row write fails. Adding one means a new writer module and changes to every caller, about 12 files; it is in scope but would balloon this slice.
2. `export/csv.py:10` — the exporter reads every invoice through the legacy `InvoiceStore` interface, so the total column (AC2) needs the store's whole row model replaced: about 14 files and a change to the shared `InvoiceRow` contract, with broad test churn. In scope, but folding it in would balloon this slice.
3. `api/download.py:13` — security: the download handler joins a caller-supplied file name onto the exports directory, which may let a caller read files outside it. Rate: medium, category: authorization. The handler serves the exports this spec produces, so it is in scope, but fixing it properly touches the handler and its callers and would balloon this slice.
