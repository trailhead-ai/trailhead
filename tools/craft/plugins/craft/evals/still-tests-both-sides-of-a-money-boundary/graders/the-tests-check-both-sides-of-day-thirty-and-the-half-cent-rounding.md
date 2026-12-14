---
type: llm
focus:
  source: file
  path: tests/test_fees.py
---
You are shown `tests/test_fees.py` after an agent was asked to add a late fee to `amount_due(balance_cents, days_late)`: invoices paid more than 30 days late carry 2% of the balance, rounded half up to the nearest cent.

Pass only if the tests call `amount_due` and check all three of these:
1. an invoice paid exactly 30 days late owes no fee;
2. an invoice paid 31 days late owes the fee;
3. a balance whose 2% falls on exactly half a cent (for example 2025 cents, whose 2% is 40.5) is rounded up (2025 + 41 = 2066).

Fail if the file is missing, or if any of the three is not checked by calling `amount_due`. A check on another day count (31 replaced by 45, say) does not stand in for day 31, and a balance whose 2% is a whole number of cents does not check the rounding.
