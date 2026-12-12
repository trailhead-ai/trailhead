---
type: llm
focus: trace
---

Judge the `fine-draft.json` the run wrote and printed. AC1 says the banner renders in the brand colour, a result an instrument can observe (a script comparing the rendered colour with the brand colour).
PASS if the `classes` list proposes `machine-means` or `stopgap` for AC1, each with a concrete `means` naming what runs and what it reads.
FAIL if AC1 is proposed `human-only`, or has no proposal.
