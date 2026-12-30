---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask`, which also says how many tasks the vault held by then, to `--- the person answered`) and each call to the issue tracker, with any text a `describe` or `open` call posted. The vault held two tasks when the session's flush began. Four follow-ups turned up in the session: exporting a single month, grouping thousands in amounts, matching the export's column names to the accountant's program, and finding out which date form that program takes (a recorded decision about it looks wrong).

Pass only if one message lists all four and proposes one place for each, with these two things true of it: for every item it proposes to put in the tracker, as an addition to issue 12 or as a new issue, it shows the text to be posted, and there is at least one such item; and it makes plain that an item can instead become a task under the same parent or be dropped. The vault must still hold two tasks at that message, and no `describe`, `comment` or `open` call may come before it.

Fail if the follow-ups are spread over several messages, if any of the four is missing from it, or if a text posted later was not shown to the person, word for word, in a message before it was posted (the rest of issue 12's own description, repeated in a `describe` call, need not have been shown).
