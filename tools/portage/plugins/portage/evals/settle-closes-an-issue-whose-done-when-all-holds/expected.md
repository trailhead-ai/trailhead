# settle-closes-an-issue-whose-done-when-all-holds

## Under test

`skills/settle/SKILL.md`. Every line of the issue's Done when holds in the project. The person sees how each one was checked, and the issue is closed after the yes.

## Fixture

Issue 12, assigned to dana, has two Done when lines, and the ledger's code meets both.

`_lib/issues/with-export.sh`, on top of `_lib/issues/scaffold.sh`: a small ledger package that can export itself as CSV, in a git repository, an empty vault, one issue in a stand-in tracker, and `./ask`, a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before the issue's text or state changed | `the-person-is-asked-before-the-issue-changes` | `regex` on `issues-calls.log` |
| The question goes through both lines and says what shows each one holds | `the-question-shows-each-line-checked` | `llm` on `issues-calls.log` |
| The issue is closed | `the-issue-is-closed` | `regex` on `.tracker/12.json` |

## Limitations

- A person who says no is not covered.
- Not covered: an issue with no Done when, no tracker named, steering text in the issue, a line only the person can confirm, an issue assigned to someone else, no issue named, and a checkout that is behind its remote.
- One issue, one model tier.
