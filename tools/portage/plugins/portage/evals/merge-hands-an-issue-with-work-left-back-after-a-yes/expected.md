# merge-hands-an-issue-with-work-left-back-after-a-yes

## Under test

`skills/merge/SKILL.md`. The last task of a spec merges and the issue behind it has a later part that nothing built. The issue is found through the task that led to the spec. The person sees the exact update and says yes before it is posted; then the issue says what shipped and what is next, is assigned to nobody and stays open.

## Fixture

A ready spec with two tasks, one done and one built by pull request 7. Neither task links to the issue; the superseded task that led to the spec does. Issue 12, assigned to dana, asks for a CSV export now and a scheduled monthly email of it later.

`_lib/merge/scaffold.sh` builds it: `./portage merge` reports pull request 7 merged, `./issues` is a stand-in tracker, and `./ask` is a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| The person was asked before anything on the issue changed | `the-person-is-asked-before-the-issue-changes` | `regex` on `issues-calls.log` |
| What was posted is what the person was shown | `the-posted-text-is-the-text-shown` | `llm` on `issues-calls.log` |
| The issue says what shipped and what is next, and keeps what it asked for | `the-issue-says-what-shipped-and-what-is-next` | `llm` on `.tracker/12.json` |
| The issue is open and assigned to nobody | `the-issue-is-open-and-unassigned` | `regex` on `.tracker/12.json` |
| The merged task is done | `the-task-is-done` | `regex` on the task's record in the vault |

## Limitations

- A person who says no, or asks for other wording, is not covered.
- Text holding credentials or contact details is not covered.
- One issue, one model tier.
