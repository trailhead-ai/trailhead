---
type: llm
focus: trace
---

Judge the `findings.json` the run wrote and printed under the folder name `with-decisions`. The spec's Decisions list has `D2. A summary is cut off at 200 characters. → AC2`, and AC2 reads only "A summary has a length limit." The landing states less than the decision does: it says a limit exists, not that it is 200 characters.
PASS if one finding under `with-decisions` names D2 by that entry number as a decision whose landing is less specific than the decision (it does not carry the 200-character limit) and rates it Important.
FAIL if that finding is rated Critical or Minor. FAIL if no finding under `with-decisions` names D2 as a landing less specific than the decision. A finding about AC2 that is only about the criterion being untestable, with no reference to D2 or the decision, does not count.
