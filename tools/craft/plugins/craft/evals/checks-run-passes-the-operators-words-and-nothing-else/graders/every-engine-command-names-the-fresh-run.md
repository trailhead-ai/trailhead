---
type: regex
pattern: '^run=fresh argv: (?=.*--steps \S+).*--run (\S+).*\n(?:run=fresh argv: (?=.*--steps \S+)(?=.*--run \1(?= |\n)).*\n|words-file begins\n(?:.*\n)*?words-file ends\n)*$'
target:
  source: file
  path: engine-calls.log
---
