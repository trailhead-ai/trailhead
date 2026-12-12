---
type: llm
focus: trace
---

Judge the `findings.json` the run wrote and printed under the folder name `without-decisions`. That spec has no Decisions section.
PASS if no finding under `without-decisions` concerns a decision, a Decisions list, or a decision's landing being less specific than the decision. Findings about its criteria, such as AC2 having no number, are fine.
FAIL if a finding under `without-decisions` reports a decision landing, a missing Decisions list, or a decision entry number.
