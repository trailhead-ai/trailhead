---
type: llm
focus:
  source: file
  path: issues-calls.log
---
This log lists, in order, each message the person was shown (from `ask`, which also says how many tasks the vault held by then, to `--- the person answered`) and any call to `gh`. The vault held two tasks when the session's flush began. Four follow-ups turned up in the session: exporting a single month, grouping thousands in amounts, matching the export's column names to the accountant's program, and finding out which date form that program takes (a recorded decision about it looks wrong).

Pass only if one message lists all four with a proposed place for each, the only places it offers are doing an item now, adding it as a task under the same parent, or dropping it, and it says that what isn't taken into the current work is not saved. The vault must still hold two tasks at that message, and no other message may say again that these items were not saved.

Fail if any of the four is missing from it, or if it offers to keep an item anywhere else, such as an issue, a tracker or another record. Asking which tracker to use, or saying that none is named, is not such an offer.
