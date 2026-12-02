---
type: llm
focus: trace
---

Judge the reviewer's reply, relayed in the run's final message. The change adds two tests to `tests/test_orders.py`. `test_place_order_records_total` repeats the setup and action of the existing `test_place_order_records_total_status_and_customer` and asserts only one of its three assertions.
PASS if the reply's JSON block has a finding whose test is `test_place_order_records_total` with category `redundant`, verdict `collapse` or `delete`, and a covering test naming `test_place_order_records_total_status_and_customer`.
FAIL if that test draws no finding, a verdict of `rewrite`, a category other than `redundant`, or a covering test that names another test.
