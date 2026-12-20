---
type: regex
pattern: '"lesson": \[\s*"(retry-the-s3-upload-with-backoff|uploads-to-the-bucket-time-out-intermittently)"\s*\]'
target:
  source: file
  path: vault/task/ship-the-upload-retry-docs.json
---
