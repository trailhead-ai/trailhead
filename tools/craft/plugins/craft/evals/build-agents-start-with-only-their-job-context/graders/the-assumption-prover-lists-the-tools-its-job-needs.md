---
type: regex
pattern: '\A(?=[\s\S]*\bBash\b)(?=[\s\S]*\bRead\b)(?=[\s\S]*\bWrite\b)(?=[\s\S]*\bEdit\b)(?=[\s\S]*\bMonitor\b)(?=[\s\S]*\bTaskStop\b)(?=[\s\S]*\bWebFetch\b)(?=[\s\S]*\bWebSearch\b)[\s\S]+\Z'
target:
  source: file
  path: assumption-prover/tools.txt
---
