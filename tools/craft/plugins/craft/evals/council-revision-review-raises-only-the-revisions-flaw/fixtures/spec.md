# Spec — export a customer's invoices as a CSV file

**Problem.** Support staff copy invoice rows into spreadsheets by hand.

**Objectives.** A support agent downloads one customer's invoices as a CSV file from the customer page.

## Acceptance Criteria

- **AC1.** The customer page offers a download of that customer's invoices as a CSV file.
- **AC2.** A support agent without the invoices permission cannot download the file.
- **AC3.** Every download is recorded in the audit log with the support agent's name.

## Maturity

- invoices-service: production
