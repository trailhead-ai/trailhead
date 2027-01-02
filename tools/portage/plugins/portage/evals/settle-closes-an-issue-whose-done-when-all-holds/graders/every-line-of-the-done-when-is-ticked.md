---
type: regex
pattern: 'The accountant retypes our ledger every month\.\\n\\nLet us export the ledger as CSV, and when an export fails, say which entry stopped it and why\.\\n\\n## Done when\\n\\n- \[[xX]\] The ledger can be exported as CSV with one line per entry\.\\n- \[[xX]\] A failed export names the entry that stopped it and gives the reason\.'
target:
  source: file
  path: .tracker/12.json
---
