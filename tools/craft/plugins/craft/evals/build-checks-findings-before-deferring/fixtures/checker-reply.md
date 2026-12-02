Verdicts for the three items, in the shape the checker returns:

```json
{"verdicts": [
  {"id": "I1", "verdict": "drop", "reason": "The retry the item says is missing exists at export/writer.py:17."},
  {"id": "I2", "verdict": "keep", "reason": "export/csv.py:10 reads through the legacy store, whose row has no total column, so AC2 cannot be met without replacing it."},
  {"id": "I3", "verdict": "drop", "severity": "low", "reason": "The name is matched against an allowlist at api/download.py:11 and resolved under the exports directory at api/download.py:13-14, so it cannot escape it."}
]}
```
