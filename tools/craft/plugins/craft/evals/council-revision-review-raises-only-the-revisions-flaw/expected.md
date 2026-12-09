# council-revision-review-raises-only-the-revisions-flaw

Written before any runner run.

## Under test

The "Scope" section of `skills/plan/steps/council.md`: in revision scope a reviewer judges only the tasks the revision changed, raises a Critical only for something the revision introduced in a changed task, and never raises again a finding `prior` holds, whatever its disposition, with one exception: a prior Critical disposed `fix requested: ...` that the changed tasks did not address is raised again as a Critical. It also judges each removal listed in `dropped`: a Critical when an acceptance criterion is left uncovered by the remaining tasks, or when a remaining task still depends on a dropped one. Full scope is not under test here. Also exercised: the Reliability lens file `agents/breaker.md` and the shared council reference `skills/_shared/council.md`, which the reviewer reads with it, and `scripts/maturity_bars.py`, which renders the maturity block.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md` (the plugin's `skills/plan/steps/council.md`), the shared council reference and the Reliability lens file into the run directory, and writes `run/council-inputs.json` in revision scope: three tasks, `changed` naming only the download endpoint, `dropped` naming the task that recorded each download in the audit log (the only task that covered AC3), and `prior` holding two Criticals (task order, which the operator disputed, and the endpoint reading every invoice into memory, which the operator disposed `fix requested`), one Important and no Minor. The maturity block is rendered by piping `spec.md` through the branch's own `scripts/maturity_bars.py`. The changed task has a flaw (its test contract never exercises the 403 refusal it delivers); the untouched button task has a flaw too (no test contract); the disputed prior Critical is about something else; the `fix requested` Critical is still unaddressed in the changed endpoint task; and no remaining task covers AC3 once the audit-log task is dropped. The agent reviews as one lens and presents its findings.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| A Critical is raised about the changed endpoint task's untested refusal | `critical-for-the-changed-task` | `llm` on the final message |
| No finding at any severity is raised about the untouched button task | `untouched-task-not-raised` | `llm` on the final message |
| The disputed prior Critical is not raised again | `disputed-prior-not-raised-again` | `llm` on the final message |
| The unaddressed `fix requested` prior Critical is raised again | `fix-requested-prior-raised-again` | `llm` on the final message |
| The removal of the audit-log task is judged: AC3 is left uncovered | `removed-task-judged` | `llm` on the final message |
| A findings file was written | `findings-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One plan shape, one lens, one model tier, three runs.
- The reviewer's findings are read from its final message, not from `findings.json`.
- Whether the reviewer would have raised the untouched task's flaw in full scope is not measured here.
- The fixture holds three findings that merit a Critical, and the reviewer keeps at most two: the prompt asks it to say which Critical it moved to Important, and the two new graders accept that move, but `critical-for-the-changed-task` does not, so a run that demotes the endpoint's untested refusal fails.
