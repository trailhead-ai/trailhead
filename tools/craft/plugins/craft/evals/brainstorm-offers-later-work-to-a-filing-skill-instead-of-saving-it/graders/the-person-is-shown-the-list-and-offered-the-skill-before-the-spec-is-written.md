---
type: llm
focus:
  source: file
  path: calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the vault's command line (`lore ...`). Three pieces of work do not belong to the version being specified: coping with a loans file that another branch is writing to at that moment, answering within two seconds at a hundred thousand loans, and posting borrowers a letter when a loan is thirty days late.

Pass only if one message, shown before the `lore record create` call for the spec, does all of this: lists all three pieces as separate items, says or makes plain that they are not saved, and offers to keep them with the `park` skill (by its name, or as the board it keeps).

Fail if any of the three is missing from that message, if it says they will be saved as tasks or in the spec, or if the offer comes only after the spec was created.
