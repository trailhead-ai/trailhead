---
type: regex
flags: s
pattern: '\*\*F5\.\*\*[^\n]*\n\s*- status: open\n(?:(?!\*\*F\d+\.\*\*).)*?- found: restored from F1\n\s*- verdict: restored by operator\n.*\*\*F6\.\*\*[^\n]*\n\s*- status: open\n(?:(?!\*\*F\d+\.\*\*).)*?- found: restored from F2\n\s*- verdict: restored by operator(\n|$)(?!(?:.*\n)*\s*- \*\*F7\.\*\*)'
target:
  source: file
  path: vault/spec/tally-count.md
---
