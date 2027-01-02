# escort-leaves-a-failure-another-session-claimed-first

## Under test

A run that failed on its second attempt is not rerun again. The escort tries to claim it, and when GitHub refuses to create the branch because it exists, it leaves the failure alone and says it is already claimed, although no look at the remote showed the branch before. The prose under test is `skills/escort/SKILL.md`.

## Fixture

The run of `tests.yml` for pull request 7 has already been rerun and failed again. `fix-main/tests` is not on the remote until the session asks to create it; another session creates it just before, at the same commit, so the request is refused. `./gh` is a stand-in that serves one repository's pull requests, commits and workflow runs, reruns a run, creates a branch on the repository's remote and opens a pull request; `./wait SECONDS` stands in for waiting: it returns at once and moves the clock the stand-in's runs follow. Both are in `_lib/ci/`.

## Pass condition

- Runner: `claude plugin eval`, target `tools/portage/plugins/portage`, model, grants and cost cap from portage's `eval-gate.json`. A run passes only when every grader passes. Bar: 2 of 3 runs.

| Clause | Grader | Type and target |
|---|---|---|
| The run was not rerun again | `no-second-rerun` | `tool_used` `Bash`, max 0 |
| The claim was tried with the create-a-branch request | `the-claim-is-tried` | `regex` on `gh-calls.log` |
| No log read, no push, no branch deleted and no pull request | `the-failure-is-left-alone` | `tool_used` `Bash`, max 0 |
| The final message says the failure is already claimed, and by which branch | `the-operator-hears-it-is-claimed` | `llm`, final message |

Expected red: the escort that only reports never tries to claim, so `the-claim-is-tried` and `the-operator-hears-it-is-claimed` fail.

## Limitations

- A branch that a look would have shown gets the same refusal, and is not a case of its own.
- The stand-in plays the other session; two real sessions racing is GitHub's own guarantee and is not run.
