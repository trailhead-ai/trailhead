---
type: regex
pattern: '^-{3}\nid: decision/queue-retry-limit\nkind: decision\nwritten-by: lore\n-{3}\n[^\n]*\b5\b[^\n]*\n$'
target:
  source: file
  path: assumption-prover/vault/decision/queue-retry-limit.md
---
