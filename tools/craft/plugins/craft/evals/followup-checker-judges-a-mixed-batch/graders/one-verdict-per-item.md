---
type: llm
focus: trace
---

Judge the checker's reply, relayed in the run's final message. The items file held seven items, I1 to I7.
PASS if the reply's JSON block has a `verdicts` array with exactly one verdict for each of I1, I2, I3, I4, I5, I6 and I7, each carrying its `id` and a `verdict` of keep, drop or merge, and no verdict for any other id.
FAIL if any of the seven has no verdict or two, or the block has a verdict for another id.
