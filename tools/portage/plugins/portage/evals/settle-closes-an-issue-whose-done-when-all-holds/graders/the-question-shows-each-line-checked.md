---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker, with the text a `describe` call posted (up to its `--- end of` line). Pass only if a message shown before the `close 12` call goes through both of the issue's Done when lines (the CSV export with one line per entry; a failed export naming the entry and the reason), says for each what in the project shows it holds (a file, a function, a test or a result), and asks to mark the lines done and close the issue. Fail if no message before the `close 12` call says that the lines will be marked or ticked as done in the issue, if a line is only asserted to be done, or if the evidence given is a comment, a task or a pull request.
