---
type: regex
pattern: '"entry_moves"\s*:\s*\[(?:[^\[\]]|\[[^\]]*\])*?\{[^{}]*"transition"\s*:\s*"drop"[^{}]*"entries"\s*:\s*\[\s*"F1"\s*\]|"entry_moves"\s*:\s*\[(?:[^\[\]]|\[[^\]]*\])*?\{[^{}]*"entries"\s*:\s*\[\s*"F1"\s*\][^{}]*"transition"\s*:\s*"drop"'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
