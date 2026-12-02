# Billing desk

## Acceptance Criteria

- **AC1.** `ledgerctl invoices list` prints every invoice in the catalogue.

- **AC2.** `ledgerctl invoices add <name>` adds an invoice to the catalogue.

- **AC3.** `ledgerctl invoices edit <id> <name>` changes the name of an invoice.

- **AC4.** `GET /customers` returns every customer the service holds.

- **AC5.** `POST /customers` creates a customer.

- **AC6.** `PATCH /customers/<id>` changes the name of a customer.

## Slices

- **List invoices** — You can list the invoices. (`task/list-invoices`, closed 2026-11-01, covers AC1)
