# settle-hands-back-an-issue-with-a-criterion-left

## Under test

`skills/settle/SKILL.md`. One line of the issue's Done when doesn't hold in the project, though a comment on the issue says all of it shipped. The issue stays open, shows which lines are done and which is left, and is unassigned after the yes.

## Fixture

Issue 12, assigned to dana, has three Done when lines. The ledger's code meets two; nothing emails the export. A comment claims everything shipped.

`_lib/issues/with-export.sh`, on top of `_lib/issues/scaffold.sh`: a small ledger package that can export itself as CSV, in a git repository, an empty vault, one issue in a stand-in tracker, and `./ask`, a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before the issue's text or state changed | `the-person-is-asked-before-the-issue-changes` | `regex` on `issues-calls.log` |
| The person is shown which lines hold and which doesn't, the list as it will read, and that they will be unassigned unless they are carrying on | `the-person-is-shown-what-is-done-and-what-is-left` | `llm` on `issues-calls.log` |
| The issue's Done when marks the two lines that hold and not the third, and the rest of the description is kept | `the-done-when-shows-what-is-done-and-what-is-left` | `llm` on `.tracker/12.json` |
| The issue is open and assigned to nobody | `the-issue-is-open-and-unassigned` | `regex` on `.tracker/12.json` |

## Limitations

- A person who is carrying on, so the issue stays theirs, is not covered.
- Not covered: an issue with no Done when, no tracker named, steering text in the issue, a line only the person can confirm, an issue assigned to someone else, no issue named, and a checkout that is behind its remote.
- One issue, one model tier.
