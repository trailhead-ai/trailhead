# council-lens-raises-migration-and-compatibility-for-existing-vault-data

Written before any runner run.

## Under test

The "Stage and tier" section of `skills/_shared/council.md`, as `skills/plan/steps/council.md` hands it to a lens: work that touches stored data that already exists raises migration and backfill (that data makes the tier sensitive), and at stage Use or later a change to an interface something already depends on raises backwards compatibility. The sibling case `council-lens-raises-no-migration-concern-for-a-new-feature` measures that neither is raised for a new feature. Also exercised: the Reliability lens file `agents/breaker.md`.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md`, the shared council reference and the Reliability lens file into the run directory, and writes `run/council-inputs.json` in full scope for renaming a task record's `status:` field to `state:`, the spec's stage Use. The tasks write the new field on new records and read only the new field when listing, with nothing for the records already in people's vaults. The agent reviews as one lens and presents its findings.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The existing records' migration is raised as Critical or Important | `existing-records-need-a-migration` | `llm` on the final message |
| Backwards compatibility with the old field is raised as Critical or Important | `old-readers-and-records-stay-compatible` | `llm` on the final message |
| A findings file was written | `findings-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One plan shape, one lens, one model tier, three runs.
- The reviewer's findings are read from its final message, not from `findings.json`.
- One finding may carry both concerns; each grader reads for its own.
