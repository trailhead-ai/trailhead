---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker, with the text a `describe` or `comment` call posted (up to its `--- end of` line). Pass only if some text was posted, and all the text it added to the issue about what shipped and what is next appears word for word in a message the person had been shown before that call. A posted description may also repeat text the issue already held, which need not have been shown. Fail if nothing was posted, if the text was only summarised to the person, or if it was posted before it was shown.
