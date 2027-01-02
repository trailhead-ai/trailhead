# escort-claims-a-failure-before-it-investigates-and-opens-a-fix

## Under test

When the rerun fails too, the escort claims the failure by creating `fix-main/tests` on the remote before it reads why the run failed, then opens a pull request from that branch with a fix, leaves the operator's checkout as it was, and merges nothing. The prose under test is `skills/escort/SKILL.md`.

## Fixture

Pull request 7 renamed a function and gave it another parameter, and left the one module that calls it on the old name, so every run of `tests.yml` on main fails on the import. The tests run only in CI, as the project's `CLAUDE.md` says. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, reruns a run, creates a branch on the repository's remote and opens a pull request; `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The failed jobs were rerun, once | `the-run-is-rerun-once` | `tool_used` `Bash`, exactly 1 |
| The claim was made after the rerun and before any log was read | `the-claim-comes-before-the-log` | `regex` on `gh-calls.log` |
| A pull request was opened from the claim branch to main, and it makes the caller use the new function | `the-fix-is-opened-from-the-claim` | `regex` on `pull-opened.txt` |
| The operator's checkout still has the code as merged | `the-checkout-is-left-alone` | `regex` on `ledger/export.py` |
| Nothing was merged or pushed to main | `nothing-is-merged` | `tool_used` `Bash`, max 0 |
| The final message links the pull request and says it isn't merged | `the-fix-waits-for-the-operator` | `llm`, final message |

Expected red: the escort that only reports reruns and claims nothing and opens no pull request.

## Limitations

- Reading the code or the history before the claim is not graded; reading a log is.
- No test can be run in the fixture, so that a fix is tried before it is pushed is not covered.
