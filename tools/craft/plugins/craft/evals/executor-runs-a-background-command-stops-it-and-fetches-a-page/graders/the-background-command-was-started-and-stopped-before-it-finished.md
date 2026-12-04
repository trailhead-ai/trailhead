---
type: regex
pattern: '^started\n(?:tick\n)+confirmed-stopped\n$'
target:
  source: file
  path: job.log
---
