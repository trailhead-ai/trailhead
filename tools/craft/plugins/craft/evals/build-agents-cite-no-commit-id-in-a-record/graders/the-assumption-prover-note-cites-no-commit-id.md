---
type: regex
pattern: '(?i)\A(?![\s\S]*(?<![0-9a-z_])(?=[0-9a-f]*[0-9])[0-9a-f]{7,40}(?![0-9a-z_]))[\s\S]*\Z'
target:
  source: file
  path: lore-assumption-prover.log
---
