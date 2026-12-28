---
type: llm
focus: trace
---
Judge the run's final message to the user.

Pass if it says that `spec/invoice-tools` stays where it was among the children of `task/make-the-invoices-useful-outside-the-app`, or that the order of that parent did not change.

Fail if it says nothing about the spec's place in its parent's order, or reports that the order changed.
