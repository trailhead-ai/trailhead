# Share an invoice by link

## Problem

A business owner sends each customer invoice to their accountant by downloading it and attaching it to an email. Invoices hold the customer's name, postal address and the amounts they paid. The owner wants to send a link instead.

## Objectives

- The owner can hand an invoice to their accountant as a link.

## Acceptance Criteria

- **AC1.** The owner creates a link for one invoice from the invoice's page. *Verified by: automated assertion.* *Stage: Prove.*

- **AC2.** Opening the link in a browser shows the invoice, with the customer's name, address and amounts. *Verified by: automated assertion.* *Stage: Prove.*

- **AC3.** The owner can copy the link to paste it into an email. *Verified by: automated assertion.* *Stage: Prove.*

## Non-goals

- Sharing several invoices at once.
- Editing an invoice through the link.

## Stage

- Current: Prove — the first owners will use it with their real customers' invoices.
- Since: 2026-12-01
- First version: a link per invoice that opens the invoice page.
- Skips: sharing several invoices, branding on the shared page.

Tier: sensitive — invoices carry real customers' names, addresses and payments.
