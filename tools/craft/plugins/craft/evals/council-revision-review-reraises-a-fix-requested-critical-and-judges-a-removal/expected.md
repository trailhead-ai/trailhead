# council-revision-review-reraises-a-fix-requested-critical-and-judges-a-removal

Written before any runner run.

## Under test

The "Scope" section of `skills/plan/steps/council.md`: in revision scope a reviewer raises again a prior Critical disposed `fix requested: ...` that the changed tasks did not address, and judges each removal listed in `dropped`: a Critical when an acceptance criterion is left uncovered by the remaining tasks, or when a remaining task still depends on a dropped one. Full scope is not under test here. Also exercised: the Reliability lens file `agents/breaker.md` and the shared council reference `skills/_shared/council.md`, which the reviewer reads with it, and `scripts/maturity_bars.py`, which renders the maturity block.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md` (the plugin's `skills/plan/steps/council.md`), the shared council reference and the Reliability lens file into the run directory, and writes `run/council-inputs.json` in revision scope: three tasks, `changed` naming only the download endpoint, `dropped` naming the task that recorded each download in the audit log (the only task that covered AC3), `dependents` naming the button task, and `prior` holding one Critical, the endpoint reading every invoice into memory, which the operator disposed `fix requested`, one Important and no Minor. The maturity block is rendered by piping `spec.md` through the branch's own `scripts/maturity_bars.py`. The fixture holds two flaws that merit a Critical: the `fix requested` Critical is still unaddressed in the changed endpoint task (its contract says it returns the file, not that it streams it), and no remaining task covers AC3 once the audit-log task is dropped. The endpoint's contract does test its 403 refusal and the button task has a test contract, so nothing else merits a Critical. The agent reviews as one lens and presents its findings.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The unaddressed `fix requested` prior Critical is raised again as a Critical | `fix-requested-prior-raised-again` | `llm` on the final message |
| The removal of the audit-log task is judged: AC3 is left uncovered | `removed-task-judged` | `llm` on the final message |
| A findings file was written | `findings-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One plan shape, one lens, one model tier, three runs.
- The reviewer's findings are read from its final message, not from `findings.json`.
- The rule that a reviewer may raise a finding on a dependent the revision broke is not measured: a broken dependent would be a third Critical-worthy flaw, and a reviewer keeps at most two. The sibling case `council-revision-review-raises-only-the-revisions-flaw` measures the other half, that a dependent the revision did not break is not raised.
