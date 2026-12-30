---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask` to `--- the person answered yes`) and each call to the issue tracker, with the text a `describe` or `open` call posted (up to its `--- end of` line; the title is on the `open` line itself). Pass only if one message, shown before the first `describe` or `open` call, says that the item about a single month goes to issue 12 and the item about grouping thousands becomes a new issue, says that an item can be dropped, and holds word for word the title and text of the new issue and all the text later added to issue 12. The rest of issue 12's description repeats what it already held and need not have been shown. Fail if any of the added text was only summarised.
