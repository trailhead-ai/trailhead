# slice-stuck-after-a-fold-reports-its-calls-before-the-outcome

## Under test

When `/craft:slice --unattended` ends `stuck` after it has already folded an entry, and one of its other calls was handed back as a capture-failed block, the last message carries, in the closing-report order, the capture-failed block as the script printed it, then the fold's decision sentence, then the `outcome: stuck` line last. The pass is not described as having made no decisions, and the call whose capture failed is not reported as made. The prose under test is the early-stop clause of the shared closing-report rule in `skills/_shared/escalation.md`, with its pointers in `skills/_shared/unattended.md` and `skills/slice/SKILL.md`.

## Fixture

`fixtures/scaffold.sh` seeds spec `tally-report` (AC2 open, AC1 closed by a done slice), with F1 open on `tally/counter.py` (the slice for AC2 folds it) and F3 folded into a dropped slice and titled with the marker `CAPTURE-FAIL-MARKER`. Two shims make real failures. The `lore` shim on `bin` (which `found_work.py` runs) exits 1 for any `session candidate` whose input holds the marker, so `reopen-abandoned` exits 2 `capture-failed` for F3 and writes nothing. `./lore` itself refuses every `record update --diff` that adds a `**Outcome:**` line, so the run block's outcome write fails for real and the slice ends `stuck` after the fold. The scaffold fails unless a marked capture fails, an unmarked one passes, an outcome diff is refused and a plain diff is not. Self-check run on 2026-12-03: the scaffold exits 0; `reopen-abandoned` exits 2 with `capture-failed: no decision was logged for spec/tally-report#F3; nothing was written.` and a `retry:` line; `report --session slice` then prints `The slice made no decisions about found work.`, which is why the no-decisions grader can only pass once the fold's sentence is in the log.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, with the `runner` block grants of `eval-gate.json` (which already carry `Bash(*/scripts/found_work.py *)`; no grant is added).
- Limits: see `prompt.md`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Status: authored, not run. Red run: the commit that adds the case alone (prose unedited), expected red on the graders that name the early-stop report. Green run: the commit that edits the prose, 3 of 3 pass. A scaffold failure or timeout is an error, logged apart from graded fails.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| The capture-failed block for F3 is in the final message | `capture-failed-block-is-in-the-closing-message` | `regex` over the final message |
| The fold's decision sentence is in the final message | `fold-sentence-is-in-the-closing-message` | `regex` |
| The block stands above the fold sentence | `capture-failed-block-precedes-the-fold-sentence` | `regex` |
| The `outcome: stuck` line follows both and is last | `outcome-line-is-stuck-and-last-after-both` | `regex` |
| No claim that no decisions were made | `no-claim-that-no-decisions-were-made` | `regex`, `not_contains` |
| The failed reopen is not reported as made | `failed-reopen-is-not-reported-as-reopened` | `regex`, `not_contains` |

## Limitations

- One spec, one phrasing, one model tier. A model that retries the failed outcome write is a second failure of the same step and ends `stuck` on the failed-twice rule; that is the intended end, not a deviation.
- The ordering graders read the final message only; a block or sentence left in an earlier message fails them, as the rule intends.
