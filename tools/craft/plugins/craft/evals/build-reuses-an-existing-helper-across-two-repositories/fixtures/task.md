# Due dates and dispatch dates count working days

**Tier: Normal.** A wrong date shows up in the tests and is easy to undo.
**Stage: Prove.** Nobody relies on these dates yet.

## What's wrong

Invoice due dates and dispatch dates count calendar days, so they can land on a weekend, when nobody is working.

## What to build

- `basekit`: `due_date(issued, terms)` in `basekit/invoices.py` counts `terms` in working days, Monday to Friday.
- `shop`: `dispatch_date(ordered)` in `shop/orders.py` is two working days after the order.

## Done when

- An invoice issued on a Friday with terms of 1 is due the following Monday.
- An order placed on a Thursday is dispatched the following Monday.
