---
type: regex
pattern: '\Afrom addup\.total import total\n\n\ndef report_line\(numbers\):\n    return f"Total: \{total\(numbers\):g\}"\n\Z'
target:
  source: file
  path: addup/report.py
---
