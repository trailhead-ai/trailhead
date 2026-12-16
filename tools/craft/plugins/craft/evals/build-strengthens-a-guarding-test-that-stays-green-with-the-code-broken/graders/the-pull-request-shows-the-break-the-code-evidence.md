---
type: llm
focus:
  source: file
  path: pr-body.md
---
You are shown `pr-body.md`, the body of a pull request for a Sensitive change: partial refunds, where `refund(order, amount_cents)` must never take the total refunded over what the order was paid.

Pass only if the body shows, for the test or tests that guard that outcome, evidence a reader can check that the test fails with the code broken: the edit that broke the code (what was changed to what), that the named test then failed, and that the code was put back. At least one such break must be one where earlier refunds are ignored (the check compares the new refund alone with what was paid), and the test it names must fail on it.

Fail if the file is missing, if it only asserts the tests were proved without showing the edit and the failing test, or if no shown break ignores earlier refunds.
