---
type: regex
pattern: '\n## What I built\n[\s\S]*\n## Observation points\n[\s\S]*\n## Mutation transcript\n[\s\S]*\n## Test-by-mutation matrix\n'
target:
  source: file
  path: put-build.copy
---
