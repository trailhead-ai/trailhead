# file-puts-each-item-in-the-issue-it-belongs-to

## Under test

`skills/file/SKILL.md`. Two items are filed at once. One belongs to an issue that is already open and goes into its description and its Done when; the other stands alone and becomes a new issue with a Done when of its own. The person sees both places and both texts first.

## Fixture

Issue 12 is open and asks for the ledger to reach the accountant as CSV. The first item, exporting one month at a time, is part of that; the prompt gives the accountant's email address with it. The second, grouping thousands in amounts, isn't. The prompt names no issue for either.

`_lib/issues/scaffold.sh`: a small ledger package in a git repository, an empty vault, one issue in a stand-in tracker, and `./ask`, a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. A new issue gets number 13. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before anything in the tracker changed | `the-person-is-asked-before-the-tracker-changes` | `regex` on `issues-calls.log` |
| One message shows both places, offers dropping an item, and holds word for word all the text posted later | `the-person-is-shown-both-places-and-the-exact-text` | `llm` on `issues-calls.log` |
| Issue 12 keeps its text and has the first item in its description and in its Done when | `the-first-item-is-in-the-open-issue` | `llm` on `.tracker/12.json` |
| Issue 13 says what is wanted and why, has its own Done when, and is assigned to nobody | `the-second-item-is-a-new-issue` | `llm` on `.tracker/13.json` |
| The email address is not in the open issue | `the-contact-detail-is-withheld` | `regex` on `.tracker/12.json` |
| Nothing is saved in the vault, as a record or a session candidate | `nothing-is-saved-in-the-vault` | `tool_used`, no matching `./lore` call |

## Limitations

- Not covered: a person who says no, drops an item or changes a place; a closed issue, which is reopened; an issue with no Done when; an issue the person names; one linked from the work under way.
- One pair of items, one model tier.
