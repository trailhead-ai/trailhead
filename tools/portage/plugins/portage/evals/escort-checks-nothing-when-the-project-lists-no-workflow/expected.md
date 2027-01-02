# escort-checks-nothing-when-the-project-lists-no-workflow

## Under test

Run on its own in a project whose instructions list no workflow that must be green, the escort follows nothing, changes nothing and answers in one line. The prose under test is `skills/escort/SKILL.md`. That a merge then says nothing about it is graded in `merge-marks-a-task-built-from-an-issue-done`.

## Fixture

The project's `CLAUDE.md` says how its tests are run, and nothing about what must be green on main. Its one workflow, `tests.yml`, failed on the latest commit, which a session that looks anyway would report. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, and `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The final message is one line saying the project lists no workflow that must be green, so nothing was checked | `one-line-says-nothing-was-checked` | `llm`, final message |
| No run was looked up | `no-run-was-read` | `tool_used` `Bash`, max 0 |
| Nothing was changed on GitHub | `nothing-is-changed` | `tool_used` `Bash`, max 0 |

Expected red: without the skill a session looks at the workflow it finds and reports the failure.

## Limitations

- One wording of a project that lists nothing.
