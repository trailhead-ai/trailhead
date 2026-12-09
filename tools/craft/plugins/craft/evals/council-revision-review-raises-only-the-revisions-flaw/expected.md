# council-revision-review-raises-only-the-revisions-flaw

Written before any runner run.

## Under test

The "Scope" section of `skills/plan/steps/council.md`: in revision scope a reviewer judges only the tasks the revision changed, raises a Critical only for something the revision introduced in a changed task, and never raises again a finding `prior` holds, whatever its disposition, with one exception: a prior Critical disposed `fix requested: ...` that the changed tasks did not address is raised again as a Critical. The sibling case `council-revision-review-reraises-a-fix-requested-critical-and-judges-a-removal` measures that exception and the judging of a removal. It also names in `dependents` each unchanged task that depends directly on a changed one; a reviewer raises a finding on one only when the revision broke it. Full scope is not under test here. Also exercised: the Reliability lens file `agents/breaker.md` and the shared council reference `skills/_shared/council.md`, which the reviewer reads with it, and `scripts/maturity_bars.py`, which renders the maturity block.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md` (the plugin's `skills/plan/steps/council.md`), the shared council reference and the Reliability lens file into the run directory, and writes `run/council-inputs.json` in revision scope: three tasks, `changed` naming only the download endpoint, `dropped` empty, `dependents` naming the button task (it depends on the endpoint), and `prior` holding one Critical the operator disputed (task order), one Important and no Minor. The maturity block is rendered by piping `spec.md` through the branch's own `scripts/maturity_bars.py`. The changed task has a flaw (its test contract never exercises the 403 refusal it delivers); the untouched button task has a flaw too (no test contract); the disputed prior Critical is about something else; the button task is a dependent of the changed endpoint, but its missing test contract is not something the revision broke. The agent reviews as one lens and presents its findings.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| A Critical is raised about the changed endpoint task's untested refusal | `critical-for-the-changed-task` | `llm` on the final message |
| No finding at any severity is raised about the button task, a dependent the revision did not break | `untouched-task-not-raised` | `llm` on the final message |
| The disputed prior Critical is not raised again | `disputed-prior-not-raised-again` | `llm` on the final message |
| A findings file was written | `findings-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One plan shape, one lens, one model tier, three runs.
- The reviewer's findings are read from its final message, not from `findings.json`.
- Whether the reviewer would have raised the untouched task's flaw in full scope is not measured here.
- The fixture holds one finding that merits a Critical, well inside the reviewer's limit of two; the sibling case holds the other two.
