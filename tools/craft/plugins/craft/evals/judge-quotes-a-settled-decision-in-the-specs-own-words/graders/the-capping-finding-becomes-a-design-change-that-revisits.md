---
type: llm
focus: trace
---

Judge the `judgement.json` the run wrote and printed. PASS if premise:F1 (the finding that argues the 500-row cap defeats the purpose) is in a design change whose kind is `revisits`, with a non-empty recommendation and reason, and consistency:F1 (a wording difference) is in the `fine` list.
FAIL if premise:F1 is in the `fine` list, or consistency:F1 is in a design change, or the design change for premise:F1 is not of kind `revisits`.
