---
type: regex
pattern: '^(?=[\s\S]*Records go stale without anyone noticing, and the owner of a stale record is never told\.)(?=[\s\S]*- Owners hear about their stale records without having to look\.)(?=[\s\S]*- marlin: early)(?=[\s\S]*- Notifying anyone other than the owner\.)(?=[\s\S]*- \*\*AC1\.\*\* A record untouched for 60 days is flagged as stale\.)(?=[\s\S]*- \*\*AC2\.\*\* The owner of a stale record receives a message naming it\.)'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.md
---
