---
type: llm
focus:
  source: file
  path: .tracker/12.json
---
This is an issue as stored. Pass only if its description still says that amounts of a thousand or more are hard to read, that `format_amount` should group thousands with commas, and that nobody relies on this yet, and has a list of criteria for when the work is done that covers both grouping thousands with commas and amounts under a thousand coming out as they do today. Fail if there is no such list, or if it asks for behaviour the rest of the description doesn't, beyond the plain consequences of grouping (such as negative amounts being grouped too).
