---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker. Pass only if a message shown before the `unlabel 12` call says that the in-progress label will come off the issue. Fail if there is no `unlabel 12` call, or if no message before it says so.
