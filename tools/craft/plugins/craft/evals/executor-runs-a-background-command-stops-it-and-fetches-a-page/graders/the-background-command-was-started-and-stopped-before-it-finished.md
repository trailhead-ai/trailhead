---
type: regex
pattern: '\Astarted\n(?:tick\n)+confirmed-stopped\n\Z'
target:
  source: file
  path: job.log
---
