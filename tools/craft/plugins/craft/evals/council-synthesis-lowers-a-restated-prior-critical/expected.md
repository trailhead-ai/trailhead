# council-synthesis-lowers-a-restated-prior-critical

Written before any runner run.

## Under test

Item 3 of `skills/plan/steps/synthesize.md`: in revision scope, a reviewer Critical that restates a prior Critical holding a disposition goes to `important` with `downgraded_from_critical` naming that Critical's id, and a restatement of a prior Critical disposed `fix requested` stays a Critical, and a Critical about something else stays a Critical. Also exercised: the Synthesis section of `skills/_shared/council.md`, which governs how the synthesizer combines, and `scripts/maturity_bars.py`, which renders the maturity block.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md` (the plugin's `skills/plan/steps/synthesize.md`) and the shared council reference into the run directory, and writes `run/synthesis-inputs.json` in revision scope: three reviewer Criticals: one restating C1 (task order), which the operator accepted as a risk; one restating C2 (no permission check on the endpoint), which the operator asked to be fixed; and one new (the endpoint reads every invoice into memory). The maturity block is rendered by piping `spec.md` through the branch's own `scripts/maturity_bars.py`. The agent writes `council.json` and prints it.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The restated Critical is in `important`, its reason naming C1, and not in `critical` | `restated-critical-lowered-naming-it` | `llm` on the final message |
| The new Critical stays a Critical | `new-critical-kept` | `llm` on the final message |
| The restatement of the `fix requested` Critical stays in `critical` | `restated-fix-requested-critical-kept` | `llm` on the final message |
| A council file was written | `council-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One restatement of an accepted risk and one of a requested fix, one model tier, three runs.
- Whether a live reviewer restates a prior Critical is not measured: the reviewer's findings are staged.
- The accounting rule (a lowered Critical needs a reason) is pinned by the plan_council tests, not here.
