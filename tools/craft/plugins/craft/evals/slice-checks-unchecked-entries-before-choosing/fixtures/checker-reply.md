Verdicts for the entries the checker was sent, in the shape the checker returns:

```json
{"verdicts": [
  {"id": "F1", "verdict": "drop", "reason": "The handle is already closed by the with-block at tally/counter.py:2."},
  {"id": "F2", "verdict": "keep", "reason": "tally/counter.py:7 splits on whitespace only, so a hyphenated word is still counted as two."},
  {"id": "F3", "verdict": "merge", "merge_into": "F2", "reason": "It describes the same word-splitting gap as the entry it merges into."},
  {"id": "F4", "verdict": "drop", "reason": "Not an item: this entry already carries a verdict."},
  {"id": "F5", "verdict": "drop", "reason": "Not an item: this entry is folded into a task."}
]}
```
