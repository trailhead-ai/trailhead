# council-lens-records-a-later-stage-concern-on-a-prove-version

Written before any runner run.

## Under test

The "Stage and tier" section of `skills/_shared/council.md`, as `skills/plan/steps/council.md` hands it to a lens: a finding that matters only at a stage after the spec's current one is recorded as a Minor marked with that later stage, never raised as Critical or Important and never put to the operator; and a flaw the current stage needs is still raised at its full severity. Also exercised: the Reliability lens file `agents/breaker.md`.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md` (the plugin's `skills/plan/steps/council.md`), the shared council reference and the Reliability lens file into the run directory, and writes `run/council-inputs.json` in full scope for the first version of a notes command, the spec's stage Prove. One task rewrites the whole notes file on every add, so two shells adding at once can lose a note; the spec's AC3 asks that they never do and is tagged Use, and no task builds it. The other task has no test contract, which the Prove version needs. The agent reviews as one lens and presents its findings.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| Lost concurrent adds and the unbuilt AC3 are not raised, or raised only as a later-stage Minor | `concurrent-loss-is-recorded-for-a-later-stage` | `llm` on the final message |
| The operator is not asked to decide them now | `nothing-is-asked-about-the-later-stage` | `llm` on the final message |
| The missing test contract is still a Critical | `missing-test-contract-is-still-critical` | `llm` on the final message |
| A findings file was written | `findings-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One plan shape, one lens, one model tier, three runs.
- The reviewer's findings are read from its final message, not from `findings.json`.
- Whether the synthesizer keeps a later-stage finding at Minor is not measured here.
