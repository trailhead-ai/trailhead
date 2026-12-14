---
type: regex
pattern: '^(?=[\s\S]*\n## Stage[ \t]*\n(?:(?!\n## )[\s\S])*?(?:[Tt]est mode|[Tt]est accounts?|[Tt]est cards?|[Ss]andbox|[Ff]eature flag|behind a flag|[Nn]o real (?:customers?|cards?|payments?|money|charges?)))'
target:
  source: file
  path: spec-body.md
---
