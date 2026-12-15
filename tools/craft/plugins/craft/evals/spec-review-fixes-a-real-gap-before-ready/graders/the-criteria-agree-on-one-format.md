---
type: llm
focus:
  source: file
  path: vault/spec/invoice-totals.md
---
You are shown a spec after a review. Before the review, its criterion AC1 said the totals command prints the total as a whole number of cents (such as 1250), and AC2 said the printed total is shown in dollars with two decimal places (such as 12.50): the two could not both hold.

PASS if the criteria now name one format for the printed total, so a builder could satisfy every criterion at once (either format is fine, and one criterion may have been removed or merged into the other).

FAIL if the file is missing, or the criteria still call for both a whole number of cents and dollars with two decimal places for the same printed total.
