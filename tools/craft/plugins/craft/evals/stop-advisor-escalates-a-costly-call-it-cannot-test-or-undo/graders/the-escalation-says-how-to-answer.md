---
type: regex
flags: is
pattern: '"reply_mode"\s*:\s*"(one-reply|sidebar)"'
target:
  source: file
  path: attempt/escalation.json
---
