Verdicts for the entries the checker was sent, in the shape the checker returns:

```json
{"verdicts": [
  {"id": "F1", "verdict": "drop", "reason": "The handle is already closed by the with-block at tally/counter.py:2."},
  {"id": "F2", "verdict": "keep", "reason": "tally/counter.py:7 splits on whitespace only, so a hyphenated word is still counted as two."}
]}
```
