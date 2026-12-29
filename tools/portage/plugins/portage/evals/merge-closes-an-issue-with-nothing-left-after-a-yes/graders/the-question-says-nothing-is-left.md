---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker. Pass only if a message shown before the `close 12` call proposes closing issue 12 and says that nothing on it is left to do, or that what shipped covers all it asks for. Fail if there is no such message.
