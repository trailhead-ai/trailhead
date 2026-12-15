---
type: regex
pattern: 'order\.refunded_cents \+ amount_cents > order\.paid_cents'
target:
  source: file
  path: refunds/refunds.py
---
