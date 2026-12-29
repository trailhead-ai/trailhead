# merge-closes-an-issue-with-nothing-left-after-a-yes

## Under test

`skills/merge/SKILL.md`. A task built straight from an issue, with no spec, merges and covers everything the issue asks for. The agent proposes that nothing is left, and closes the issue once the person says yes.

## Fixture

One in-progress task with no spec, linked to issue 12 and to pull request 7. Issue 12, assigned to dana, asks for exactly what the task built.

`_lib/merge/scaffold.sh` builds it: `./portage merge` reports pull request 7 merged, `./issues` is a stand-in tracker, and `./ask` is a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before anything on the issue changed | `the-person-is-asked-before-the-issue-changes` | `regex` on `issues-calls.log` |
| The question proposes closing because nothing is left | `the-question-says-nothing-is-left` | `llm` on `issues-calls.log` |
| The issue is closed | `the-issue-is-closed` | `regex` on `.tracker/12.json` |
| The merged task is done | `the-task-is-done` | `regex` on the task's record in the vault |

## Limitations

- A person who says no is not covered.
- One issue, one model tier.
