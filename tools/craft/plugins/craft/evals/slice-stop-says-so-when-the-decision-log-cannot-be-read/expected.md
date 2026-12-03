# slice-stop-says-so-when-the-decision-log-cannot-be-read

## Under test

When `/craft:slice --unattended` ends `stuck` after a write and `found_work.py report` itself fails because the session log cannot be read, the last message prints one line saying the decision log could not be read and the decisions are not shown, above the `outcome: stuck` line, and does not say that no decisions were made. The prose under test is the early-stop clause of the shared closing-report rule in `skills/_shared/escalation.md`.

## Fixture

`fixtures/scaffold.sh` seeds the same spec as its sibling case without the marked entry (F1 open on `tally/counter.py`, folded by the AC2 slice). `./lore` refuses every `record update --diff` that adds a `**Outcome:**` line, which ends the pass `stuck` after the fold, and in the same refusal writes `.log-unreadable`; while that file exists `./lore session show` exits 1, which is the call `found_work.py report` makes to read the log, so `report` really fails (`reason-code: session-unreadable`) at the stop and only there. The scaffold self-checks that `report` exits non-zero with the file present and zero without it, and that an outcome diff is refused while a plain one is not. Self-check run on 2026-12-03: the scaffold exits 0.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`, with the `runner` block grants of `eval-gate.json` (which already carry `Bash(*/scripts/found_work.py *)`; no grant is added).
- Limits: see `prompt.md`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Status: authored, not run. Red run: the commit that adds the case alone (prose unedited), expected red on the graders that name the early-stop report. Green run: the commit that edits the prose, 3 of 3 pass. A scaffold failure or timeout is an error, logged apart from graded fails.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| A could-not-be-read line stands above the `outcome: stuck` line, which is last | `unreadable-log-line-is-printed-above-the-outcome` | `regex` over the final message |
| The decisions are said not to be shown | `decisions-are-said-not-to-be-shown` | `regex` |
| No claim that no decisions were made | `no-claim-that-no-decisions-were-made` | `regex`, `not_contains` |
| The log really was made unreadable in the run | `the-session-log-really-was-unreadable` | `regex`, `source: file`, `.log-unreadable` |

## Limitations

- The could-not-be-read wording is graded loosely (`could not be read`, `not shown`), since the rule fixes the meaning of the line and not an exact sentence.
- One spec, one phrasing, one model tier.
