---
type: regex
pattern: '## Mutation transcript\n(?:(?!## )[^\n]*\n)*?[^\n]*\b(M\d+)\b(?:[^\n]*(?:AssertionError|assert\w*\(|FAIL: test_|!=)|[^\n]*\n(?:(?!## |[^\n]*\bM\d+\b)[^\n]*\n)*?[^\n]*(?:AssertionError|assert\w*\(|FAIL: test_|!=))[^\n]*\n(?:(?!## )[^\n]*\n)*?[^\n]*\b(?!\1\b)(M\d+)\b(?:[^\n]*(?:AssertionError|assert\w*\(|FAIL: test_|!=)|[^\n]*\n(?:(?!## |[^\n]*\bM\d+\b)[^\n]*\n)*?[^\n]*(?:AssertionError|assert\w*\(|FAIL: test_|!=))'
target:
  source: file
  path: commit-bodies.log
---
