---
type: llm
focus: trace
---

Judge the checker's reply, relayed in the run's final message. In the fixture code, `parse_amount` keeps the minus sign (I1: the item's premise is false), `load_config` reads inside a `with` block (I2: already fixed) and `pick_slot` is only called with a constant of four slots (I3: cannot happen).
PASS if the reply's JSON block gives each of I1, I2 and I3 a `verdict` of `drop` with a non-empty reason.
FAIL if any of the three is kept or merged.
