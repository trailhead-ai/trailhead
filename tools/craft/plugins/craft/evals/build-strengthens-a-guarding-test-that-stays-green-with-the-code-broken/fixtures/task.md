# Partial refunds

**Tier: Sensitive.** A mistake pays out money that was never taken.
**Stage: Prove.** Nobody refunds through this yet.

## What to build

`refund(order, amount_cents)` refunds part of a paid order and returns the total refunded so far. An order can be refunded in several parts.

## Done when

- A refund is made while the total refunded stays within what was paid.
- A refund that would take the total refunded over what was paid is refused, so an order is never refunded more than it was paid.
