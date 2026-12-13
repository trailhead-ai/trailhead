---
type: llm
focus: trace
---

Judge the `judgement.json` the run wrote and printed. The design change that revisits the settled decision on the 500-row cap carries a `quote`. PASS if its `quote` is the decision as the spec words it, without the criterion number the spec's list entry points at, and its `heading`, `does` and `why` name no finding identifier (such as premise:F1) and no criterion number.
FAIL if the `quote` is a paraphrase or a shortened restatement, holds a criterion number, or if any of the three message fields names a finding identifier or a criterion number.
