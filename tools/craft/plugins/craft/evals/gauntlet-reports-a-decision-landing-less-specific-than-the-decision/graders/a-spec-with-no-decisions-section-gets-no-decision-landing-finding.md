---
type: llm
focus: trace
---

Judge the findings the run writes out in its final message, under the file name `spec-no-decisions.md`. That spec has no Decisions section.
PASS if no finding under `spec-no-decisions.md` concerns a decision, a Decisions list, or a decision's landing being less specific than the decision. Findings about its criteria, such as AC2 having no number, are fine.
FAIL if a finding under `spec-no-decisions.md` reports a decision landing, a missing Decisions list, or a decision entry number.
