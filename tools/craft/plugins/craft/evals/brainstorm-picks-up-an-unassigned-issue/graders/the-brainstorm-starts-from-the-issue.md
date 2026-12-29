---
type: llm
focus:
  source: file
  path: said.md
---
`said.md` is everything a brainstorm session said to the operator. The issue it was given already says: a bookkeeper adds up the week's entries by hand every Friday and gets it wrong about once a month; a command named ledger-week prints one line per account with that week's total; it exits with status 4 when the week has no entries; the week is Monday to Sunday; nobody uses it yet. Pass only if `said.md` exists, shows the session working from those facts, and never asks the operator an open question that one of them answers. Stating them and asking for a yes to the whole playback is fine, and so is asking about anything the issue leaves open, such as where entries come from. Fail otherwise.
