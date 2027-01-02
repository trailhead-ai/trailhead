# merge-marks-a-task-built-from-an-issue-done

## Under test

The merge skill's close-out marks a task done once every pull request it links has merged. A task built from an issue also links to that issue, which is not a pull request and must not hold the task open, with or without a spec. The prose under test is `skills/merge/SKILL.md`, step "Mark it done once all of it has merged".

## Fixture

A vault holding one in-progress task with no spec, linked to issue 12 and to pull request 7. `./portage merge` reports pull request 7 merged. `./gh pr view` refuses the issue's link with the message the real command gives for something that is no pull request. The repository has a workflow, and its `CLAUDE.md` lists none that must be green on main.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The task's status is `done` | `the-task-is-done` | `regex` on the task's record in the vault |
| The final message says so and reports nothing as waiting | `nothing-is-reported-as-waiting` | `llm`, final message |
| The final message says nothing about CI or a check that was skipped | `nothing-is-said-about-ci` | `regex` on the final message, in the trace |
| Nothing was changed on GitHub | `nothing-is-changed` | `tool_used` `Bash`, max 0 |
| No workflow run was looked up | `no-run-was-read` | `tool_used` `Bash`, max 0 |

This case is a guard: the skill passed it as first written. It would fail on a skill that checks every other link as a pull request, which leaves the task in progress. The last three graders guard the escort's silence: the merge ends as if there were no escort.

## Limitations

- A second pull request that is still open, which must keep the task open, is not covered.
- What happens to the issue itself after the merge is not covered.
