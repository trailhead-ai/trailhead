---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker, with the text a `comment` or `describe` call posted (up to its `--- end of` line). Pass only if one single message, shown before the first `comment`, `describe`, `unassign` or `close` call, does all of this: it goes through both Done when lines of issue 12, asks to close issue 12, and holds the text of the comment later posted on issue 3. Small differences in layout between the two texts don't matter. Fail if the comment was only mentioned or summarised, or was put to the person in a message of its own.
