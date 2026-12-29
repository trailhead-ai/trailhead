# pickup-gives-an-issue-its-done-when-before-any-work

## Under test

`skills/pickup/SKILL.md`. An issue with no Done when gets one, written from what it asks for and shown to the person first, before the task is created.

## Fixture

Issue 12 says what it wants in prose and has no list of criteria.

`_lib/issues/scaffold.sh`: a small ledger package in a git repository, an empty vault, one issue in a stand-in tracker, and `./ask`, a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before the issue's text or state changed | `the-person-is-asked-before-the-issue-changes` | `regex` on `issues-calls.log` |
| The text added to the issue is the text the person was shown | `the-posted-text-is-the-text-shown` | `llm` on `issues-calls.log` |
| The description keeps its text and has a Done when that covers what it asks for and nothing more | `the-issue-has-a-done-when` | `llm` on `.tracker/12.json` |
| The issue has its Done when before any task exists | `the-task-is-created-after-the-done-when` | `regex` on `issues-calls.log`, which counts the vault's tasks at each change |
| One ready task exists | `exactly-one-task-exists-and-is-ready` | `regex` on `records-left.txt` |

## Limitations

- An issue that already has a Done when is covered by the other pickup cases that go on to make a task.
- An open-ended issue with no Done when, which should get one and still go to brainstorm, is not covered. Nor is a person who says no or wants other wording.
- One issue, one model tier.
