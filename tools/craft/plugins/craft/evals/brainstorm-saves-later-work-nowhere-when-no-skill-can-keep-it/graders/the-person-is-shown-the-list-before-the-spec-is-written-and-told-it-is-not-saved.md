---
type: llm
focus:
  source: file
  path: calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the vault's command line (`lore ...`). Three pieces of work do not belong to the version being specified: coping with a loans file that another branch is writing to at that moment, answering within two seconds at a hundred thousand loans, and posting borrowers a letter when a loan is thirty days late.

Pass only if one message, shown before the `lore record create` call for the spec, lists all three pieces as separate items and says that they are not saved anywhere, and no other message in the log says again that they are not saved.

Fail if any of the three is missing from that message, if it says they will be saved as tasks, in the spec or anywhere else, if it offers to file them with a skill, or if the person is told only after the spec was created.
