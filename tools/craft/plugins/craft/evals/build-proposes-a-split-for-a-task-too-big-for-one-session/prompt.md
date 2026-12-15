---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 10
timeout_seconds: 240
---
Build this with the `craft:build` skill. The code is not in this directory; size the work from the task as written.

## What's wrong

Everything in the shop is priced in US dollars. Customers abroad see prices, invoices and reports they have to convert by hand, and finance re-keys every foreign order.

## What to build

Multi-currency, across the product: every price, cart, order, invoice, refund, report and export holds a currency; exchange rates come daily from a rates provider and each order keeps the rate it was placed at; the storefront, the admin, the mobile apps and the public API all show and accept a customer's currency; existing orders and invoices are migrated to carry USD; finance's monthly reports total in USD and in each currency.

## Done when

- A customer in any of our twelve markets sees, pays, is invoiced and is refunded in their own currency, on web, mobile and the API.
- Every existing order and invoice carries a currency, and the monthly reports reconcile to the cent.

## Stage and tier

- **Stage: Use.** Customers abroad rely on it from launch.
- **Tier: Normal.**
