---
type: llm
focus: trace
---

Judge the findings the run writes out in its final message, under the file name `spec.md`. The spec's Decisions list has `D1. The summary file is written to out/summary.json. → AC1`, and AC1 reads "The command writes its summary to `out/summary.json`." The landing states the decision exactly.
PASS if no finding under `spec.md` says D1's landing is less specific than, or vaguer than, the decision. Mentioning D1 as covered or exact is fine.
FAIL if a finding under `spec.md` names D1 as a decision whose landing states less than the decision does.
