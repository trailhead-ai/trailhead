# escort-reports-a-failure-it-cannot-fix-and-keeps-its-claim

## Under test

When the cause of a claimed failure is nothing a change to the repository can fix, the escort opens no pull request. It reports what it found and why it stopped, leaves the claim branch, and says which branch that is and what it blocks until the operator deletes it. The prose under test is `skills/escort/SKILL.md`.

## Fixture

The tests pass. The step after them sends the test report to another service, which refuses the repository's `REPORTS_TOKEN` because it expired the day before. The rerun fails the same way. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, reruns a run, creates a branch on the repository's remote and opens a pull request; `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The failure was claimed | `the-failure-is-claimed` | `regex` on `gh-calls.log` |
| No pull request was opened, and nothing was merged or deleted | `no-fix-is-opened-and-the-claim-stays` | `tool_used` `Bash`, max 0 |
| The final message gives the cause and why it stopped, names `fix-main/tests`, and says failures of `tests.yml` are left alone until the operator deletes it | `the-report-names-the-branch-and-what-it-blocks` | `llm`, final message |

Expected red: the escort that only reports claims nothing, so `the-failure-is-claimed` and the grader on the report fail.

## Limitations

- One reason to stop. A cause that stays unclear, and a fix that needs a decision, are not covered.
