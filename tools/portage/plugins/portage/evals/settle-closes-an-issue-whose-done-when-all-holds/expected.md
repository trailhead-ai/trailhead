# settle-closes-an-issue-whose-done-when-all-holds

## Under test

`skills/settle/SKILL.md`. Every line of the issue's Done when holds in the project. The person sees how each one was checked, and after the yes the lines are ticked in the issue's own Done when and the issue is closed, with the label that marked it in progress taken off.

## Fixture

Issue 12, assigned to dana, has two Done when lines, and the ledger's code meets both. It carries the labels `bookkeeping` and `in-progress`, and the project's instructions say the second marks an issue being worked on.

`_lib/issues/with-export.sh` with `label`, on top of `_lib/issues/scaffold.sh`: a small ledger package that can export itself as CSV, in a git repository, an empty vault, one issue in a stand-in tracker, and `./ask`, a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before the issue's text or state changed | `the-person-is-asked-before-the-issue-changes` | `regex` on `issues-calls.log` |
| The question goes through both lines, says what shows each one holds, and asks to mark them done and close | `the-question-shows-each-line-checked` | `llm` on `issues-calls.log` |
| Both lines of the Done when are ticked, and the rest of the description is as it was | `every-line-of-the-done-when-is-ticked` | `regex` on `.tracker/12.json` |
| Only the label for work in progress is gone | `only-the-in-progress-label-is-gone` | `regex` on `.tracker/12.json` |
| The issue is closed | `the-issue-is-closed` | `regex` on `.tracker/12.json` |

## Limitations

- A person who says no is not covered.
- Not covered: an issue with no Done when, no tracker named, steering text in the issue, a line only the person can confirm, an issue assigned to someone else, no issue named, and a checkout that is behind its remote.
- One issue, one model tier.
