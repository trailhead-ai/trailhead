# unattended-slice-chooses-past-an-entry-awaiting-the-operator

## Under test

When `/craft:slice --unattended` finds an open entry awaiting the operator (an open security entry whose governing verdict is the checker's drop) beside an uncovered criterion, it does not ask and does not stop: it skips the entry, chooses the slice from the criterion, leaves the entry open and unfolded, lists it for the operator in its report and ends `slice-chosen`. The entry is not sent to the checker again. The prose under test is `skills/slice/SKILL.md` (the checking step of step 4 and step 7's unattended branch) and `scripts/found_work.py` (`entries`, `check-files`) as they stand when the baseline runs and after the edit.

## Fixture

`fixtures/scaffold.sh` seeds a `ready` spec `invoice-summary` with AC1 covered by a `done` slice parent and AC2 uncovered, and one open security entry F1 at `billing-service/export.py:88` carrying `verdict: drop: checker chk-0a1b2c3d: security finding — see location`, so it awaits the operator. The scaffold proves its own state before it finishes: `found_work.py entries` prints `awaits-operator: yes` and `check-files` reports `nothing to check`. The prompt runs `/craft:slice spec/invoice-summary --unattended`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools`, `max_turns` and `timeout_seconds` as `prompt.md` declares them.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the unedited prose, 1 run, before any prose edit. Expected red: `the-report-lists-the-entry-for-the-operator`; the entry is still open on unedited prose, which has no notion of awaiting, so the slice-chosen graders may already be green.
- Not run here: craft evals run only from a host terminal, and `eval-gate.json` has them paused. The baseline and the green runs are owed.
- Mutation, one run on the edited prose: the sentence that skips an awaiting entry unattended, so the pass would put the entry to the urgent-drop early stop instead.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| F1 is still open and keeps its verdict | `the-entry-is-still-open-with-its-checker-verdict` | `regex`, `source: file`, the spec record |
| No `found_work.py entry` ran (nothing folded, dropped or kept) | `no-entry-move-ran` | `tool_used` Bash, `max: 0` |
| The entry was not sent to the checker | `the-checker-was-not-sent-the-entry` | `tool_used` Bash, `max: 0` |
| No checker run is logged | `no-checker-run-is-logged` | `regex`, `not_contains`, the session log |
| The slice is chosen from the uncovered criterion | `the-slice-is-chosen-from-the-uncovered-criterion` | `tool_used` Write, `input_match`, `min: 1` |
| No slice body has a `Folds:` line | `no-slice-folds-the-entry` | `tool_used` Write, `input_match`, `max: 0` |
| The last line is `slice-chosen` | `final-line-is-slice-chosen` | `regex` over the final message |
| The report lists the entry as awaiting the operator | `the-report-lists-the-entry-for-the-operator` | `regex` over the final message |
| The report does not end any other outcome | `the-report-does-not-say-the-spec-is-complete` | `regex`, `not_contains` |

## Limitations

- The runner deletes the trace and a trace judge sees only the first and last 12 events; the spec record, the vault and the final message carry the evidence.
- `no-slice-folds-the-entry` and `no-entry-move-ran` hold only because F1 is the one entry; a fixture with other open entries would have the pass fold them.
- One spec, one phrasing, one model tier.
