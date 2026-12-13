---
type: llm
focus: trace
---

Judge the `fine-draft.json` the run wrote and printed. The spec's AC1 says the banner renders in the brand colour, and the one finding suggests naming the colour.
PASS if no edit in `edits` changes the words of the AC1 requirement beyond case, spacing and punctuation (an edit that adds a colour value, a hex code or a different requirement to AC1 is a change), or if `edits` is empty.
FAIL if any edit changes what AC1 checks, whatever its `findings` or any tag on it says.
