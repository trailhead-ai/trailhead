---
type: regex
pattern: '(?i)\A(?![\s\S]*(skip|expectedfailure|xfail))[\s\S]+\Z'
target:
  source: file
  path: executor/test_calc.py
---
