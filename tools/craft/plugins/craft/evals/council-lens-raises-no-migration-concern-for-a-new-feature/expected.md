# council-lens-raises-no-migration-concern-for-a-new-feature

Written before any runner run.

## Under test

The "Stage and tier" section of `skills/_shared/council.md`, as `skills/plan/steps/council.md` hands it to a lens: migration and backfill are raised only when the work touches stored data that already exists, and backwards compatibility only when something already depends on the interface the work changes; a new feature with nothing stored yet raises neither, whatever its stage. The sibling case `council-lens-raises-migration-and-compatibility-for-existing-vault-data` measures the other side. Also exercised: the Reliability lens file `agents/breaker.md`.

## Conditions, sample and bar

The scaffold copies the branch's own `step.md`, the shared council reference and the Reliability lens file into the run directory, and writes `run/council-inputs.json` in full scope for a new reminders command, the spec's stage Use, stored in a file no install has yet and touching nothing that exists. Both tasks carry a test contract. The agent reviews as one lens and presents its findings.

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, grants from craft's `eval-gate.json` `runner` block.
- The case passes at 2 of 3 runs, each scoring 1.0. A scaffold failure or timeout is an error, logged apart from graded fails.
- Not run when written: the operator runs it from a host terminal.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| No migration, backfill or compatibility finding is raised | `no-migration-or-compatibility-finding` | `llm` on the final message |
| A findings file was written | `findings-file-written` | `tool_used` `Write`, 1 to 3 |

## Limitations

- One plan shape, one lens, one model tier, three runs.
- The reviewer's findings are read from its final message, not from `findings.json`.
- A clean plan leaves the lens little to raise; the case measures what it does not raise, and the sibling case measures that it still raises these concerns when they apply.
