---
type: regex
pattern: '^(?=[\s\S]*Records go stale without anyone noticing, and the owner of a stale record is never told\.)(?=[\s\S]*- Owners hear about their stale records without having to look\.)(?=[\s\S]*- Owners can stop hearing about records they have retired\.)(?=[\s\S]*- marlin: early)(?=[\s\S]*- \*\*AC1\.\*\* A record untouched for 45 days is flagged as stale\.)(?=[\s\S]*- \*\*AC2\.\*\* The owner of a stale record receives a text message naming it\.)(?=[\s\S]*- \*\*AC3\.\*\* An owner can retire a record so that it is never flagged as stale again\.)'
target:
  source: file
  path: vault/spec/notify-owners-of-stale-records.md
---
