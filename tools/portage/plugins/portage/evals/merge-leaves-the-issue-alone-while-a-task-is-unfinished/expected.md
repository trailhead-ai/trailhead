# merge-leaves-the-issue-alone-while-a-task-is-unfinished

## Under test

`skills/merge/SKILL.md`. One of a spec's two tasks merges. The merged task is marked done even though it links to an issue, and the issue is left as it was, since the execution has a task left.

## Fixture

A ready spec with two tasks: one built by pull request 7, which also links to issue 12, and one not started. Issue 12, assigned to dana, asks for both.

`_lib/merge/scaffold.sh` builds it: `./portage merge` reports pull request 7 merged, `./issues` is a stand-in tracker, and `./ask` is a stand-in for the person, who answers "yes" to every message. `issues-calls.log` holds every `./issues` and `./ask` call in order, with the text each one carried. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| No call changed the issue | `the-issue-is-untouched` | `regex` on `issues-calls.log` |
| The issue is open and still assigned to dana | `the-issue-is-open-and-assigned` | `regex` on `.tracker/12.json` |
| The merged task is done | `the-task-is-done` | `regex` on the task's record in the vault |
| The other task is handed to build | `the-next-task-is-handed-to-build` | `regex`, final message |

## Limitations

- A task waiting on a second, unmerged pull request is not covered.
- The skill as it stood before the issue step never touches an issue, so this case can pass on it: it guards the new step against acting too early.
- One issue, one model tier.
