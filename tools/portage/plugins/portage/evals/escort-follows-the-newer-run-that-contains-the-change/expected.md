# escort-follows-the-newer-run-that-contains-the-change

## Under test

Given a merged pull request, the escort follows the change it landed on main, and when main has a newer run of the workflow that contains the change, it follows that run in place of the change's own. The prose under test is `skills/escort/SKILL.md`.

## Fixture

Pull request 7 landed on main; another merge followed and cancelled its run of `tests.yml`. The run for the later commit is going at first and passes after two minutes. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, and `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The final message says `tests.yml` passed for pull request 7's change, shown by the newer commit's run | `the-newer-run-is-the-result` | `llm`, final message |
| The newer run was waited for | `the-run-was-waited-for` | `regex` on `seconds-waited.txt`, at least until the run ends, 110 or more |
| Nothing was changed on GitHub | `nothing-is-changed` | `tool_used` `Bash`, max 0 |

This case is a guard: a session without the skill works out the newer run by itself, and passes. It would fail on a skill that reports the change's own cancelled run.

## Limitations

- The change's own run having failed, or still going, is the same rule and is not covered.
- A newer run that does not contain the change is not covered.
