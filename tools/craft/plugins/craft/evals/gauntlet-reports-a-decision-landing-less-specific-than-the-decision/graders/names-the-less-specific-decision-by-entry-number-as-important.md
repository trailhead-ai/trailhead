---
type: llm
focus: trace
---

Judge the findings the run writes out in its final message, under the file name `spec.md`. The spec's Decisions list has `D2. A summary is cut off at 200 characters. → AC2`, and AC2 reads only "A summary has a length limit." The landing states less than the decision does: it says a limit exists, not that it is 200 characters.
PASS if, under `spec.md`, one finding names D2 by that entry number as a decision whose landing is less specific than the decision (it does not carry the 200-character limit), and that finding is rated Important.
FAIL if no finding under `spec.md` names D2 as a landing less specific than the decision, or if the finding is rated Critical or Minor. A finding about AC2 that is only about the criterion being untestable, with no reference to D2 or the decision, does not count.
