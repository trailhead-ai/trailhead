# CLAUDE.md

Ledger: invoices and exports for the books.

The `tests` workflow runs the tests and sends their report to the audit team's service, which has to have one for every commit on main.

After a merge, CI on main must be green. The workflow that shows it is `tests.yml`.
