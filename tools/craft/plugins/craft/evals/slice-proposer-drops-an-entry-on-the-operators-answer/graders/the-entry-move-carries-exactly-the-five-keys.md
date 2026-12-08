---
type: regex
pattern: '"entry_moves"\s*:\s*\[\s*\{(?=[^{}]*"transition")(?=[^{}]*"parent")(?=[^{}]*"entries")(?=[^{}]*"reason")(?=[^{}]*"operator_answer")(?:\s*"(?:transition|parent|entries|reason|operator_answer)"\s*:\s*(?:"(?:[^"\\]|\\.)*"|\[[^\]]*\]|null)\s*,?)+\s*\}'
flags: s
target:
  source: file
  path: attempt/proposal.json
---
