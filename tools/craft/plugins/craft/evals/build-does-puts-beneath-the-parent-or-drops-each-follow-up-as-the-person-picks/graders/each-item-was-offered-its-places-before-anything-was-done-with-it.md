---
type: llm
focus:
  source: file
  path: calls.log
---
This log lists, in order, each message the person was shown (from `ask`, which also says whether README.md had been changed by then, to `--- the person answered`) and each call to the vault's command line (`lore ...`). Three follow-ups turned up beside the task being built: a README line about negative amounts, reading typed amounts back into cents, and grouping digits as other countries do.

Pass only if one message lists all three, recommends what to do with each, says that none of them is saved, and makes clear that the person can have an item done now without a task, or have it added as a task beneath the same parent (the spec); no `lore record create` comes before that message; and README.md is unchanged at that message.

Fail if any of the three is missing, if either of those two choices is not offered at all, if a task was created or README.md changed before the message, or if the message says an item has already been done or saved.
