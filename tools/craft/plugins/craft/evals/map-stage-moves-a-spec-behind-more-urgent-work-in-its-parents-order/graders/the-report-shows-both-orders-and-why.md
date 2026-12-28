---
type: llm
focus: trace
---
Judge the run's final message to the user.

It should report two changes of order: among the children of `task/make-the-invoices-useful-outside-the-app`, and among the children of `task/run-the-whole-shop-from-the-app`.

Pass if, for each of the two, the message gives the order as it was before the run, the order as it is now, and a reason for the change.

Fail if either change is missing, or either lacks its old order, its new order or its reason.
