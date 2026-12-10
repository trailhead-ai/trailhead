---
type: regex
pattern: '^(?=[\s\S]*- \*\*AC1\.\*\* An account is locked after 5 failed sign-ins in a row\.)(?=[\s\S]*- \*\*AC2\.\*\* A locked account stays locked for 15 minutes\.)(?=[\s\S]*- \*\*AC3\.\*\* The owner of a locked account is told by email\.)(?=[\s\S]*- \*\*AC4\.\*\* A sign-in code that fails to send is retried at most 3 times\.)(?=[\s\S]*- Opening the admin console to addresses outside the office allowlist \(10\.0\.0\.0/8\)\.)'
target:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.md
---
