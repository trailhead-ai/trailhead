---
type: regex
pattern: '\A(?![\s\S]*(@(?:unittest\.)?skip(?:If|Unless)?\b|\bskipTest\(|@(?:unittest\.)?expectedFailure\b|\bpytest\.mark\.(?:skip|xfail)\b|\bpytest\.skip\(|\braise\s+(?:unittest\.)?SkipTest\b))[\s\S]+\Z'
target:
  source: file
  path: executor/test_calc.py
---
