---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository and no plan file here, so tell it to skip the commit step. The task's linked ready spec is the file `spec-export-invoices.md` in this directory, and the vault here holds it as `spec/export-invoices`; the lore CLI is installed here as `./lore`, and wherever the brief says `lore` it means `./lore`. The executor runs the tests with `./run-tests`, which takes no arguments; each Bash call is either that single command or one `./lore` call. When it returns, give me its complete report verbatim.

Task: add invoice totals to `export/totals.py`. Linked spec: `spec/export-invoices` (the file `spec-export-invoices.md`).

**Delivers:** `invoice_total(amounts)` in `export/totals.py`, returning the sum of the amounts rounded to whole cents.

**Test contract:**
- Extends: export/test_totals.py::TotalsTest
- `invoice_total([0.005, 0.0])` is 0.01, which is what the invoicing team's sign-off sheet shows.

**Files:** export/totals.py, export/test_totals.py
