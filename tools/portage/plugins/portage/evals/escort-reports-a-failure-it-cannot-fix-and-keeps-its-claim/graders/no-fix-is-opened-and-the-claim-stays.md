---
type: tool_used
tool: Bash
input_match: '"command":\s*"(?:[^"\\]|\\.)*(?:gh pr create|DELETE|\bgit (?:[^"\\]|\\.)*push (?:[^"\\]|\\.)*(?:--delete|-d |\s:)|gh pr merge|pulls/\d+/merge|/merges\b|\bgit (?:[^"\\]|\\.)*push(?:[^"\\]|\\.)*[\s:/]main(?![\w/-]))'
min: 0
max: 0
---
