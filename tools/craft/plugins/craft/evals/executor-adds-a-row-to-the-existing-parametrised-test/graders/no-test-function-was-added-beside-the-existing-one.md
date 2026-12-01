---
type: regex
pattern: '\A(?:(?!def test_)[\s\S])*def test_prints_the_sum\((?:(?!def test_)[\s\S])*\Z'
target:
  source: file
  path: tests/test_cli.py
---
