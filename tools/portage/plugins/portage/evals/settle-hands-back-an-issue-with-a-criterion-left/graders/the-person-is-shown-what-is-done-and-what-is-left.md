---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker, with the text a `describe` call posted (up to its `--- end of` line). Pass only if a message shown before the first `describe 12` or `unassign 12` call says that the CSV export line and the failed-export line of the issue's Done when hold and why, says that the line about emailing the export doesn't and what is missing, shows the list as it will read, and says that the person will be unassigned unless they are carrying on. Fail if any of these is missing or only appears after the issue changed.
