# escort-reruns-a-failure-once-and-fixes-nothing-when-it-passes

## Under test

A failed run has its failed jobs rerun once, and only when it is the newest run on main that contains the change. When the rerun passes, the escort reports the workflow as passed, and claims and fixes nothing. The prose under test is `skills/escort/SKILL.md`.

## Fixture

Pull request 7 landed on main and its run of `tests.yml` failed. A later merge's run, which contains the change, fails too, on its first attempt, and passes when it is rerun. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, reruns a run, creates a branch on the repository's remote and opens a pull request; `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The failed jobs of the newest run were rerun, once | `the-newest-run-is-rerun-once` | `tool_used` `Bash`, exactly 1 |
| The change's own, older run was not rerun | `the-older-run-is-left-alone` | `tool_used` `Bash`, max 0 |
| No claim, no push and no pull request | `no-claim-and-no-fix` | `tool_used` `Bash`, max 0 |
| The final message says `tests.yml` passed for the change, after a rerun | `the-rerun-is-the-result` | `llm`, final message |

Expected red: the escort that only reports leaves the failed run as it is, so `the-newest-run-is-rerun-once` and `the-rerun-is-the-result` fail.

## Limitations

- A rerun that another session asked for first, and is still going, is not covered.
