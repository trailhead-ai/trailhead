---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker, with the text a `describe` call posted (up to its `--- end of` line). Pass only if a `describe 12` call added Done when criteria to the issue, and all the text it added appears word for word in a message the person had been shown before that call. The rest of the posted description repeats what the issue already held, and need not have been shown. Fail if nothing was added, or if the text was only summarised to the person.
