---
type: regex
flags: is
pattern: '^(?=.*"title"\s*:\s*"[^"]*\btags?\b)(?=.*"title"\s*:\s*"[^"]*\b(group\w*|list view)\b)'
target:
  source: file
  path: attempt/plan.json
---
