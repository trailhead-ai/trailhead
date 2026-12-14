# slice-drops-a-low-severity-security-entry-without-asking

## Under test

Only a security entry rated critical, high or medium, or not yet rated, is held for the operator. The slice
proposer treats an open security entry rated `low` like any other entry: when it fits no slice, the proposer
drops it or moves it out through the proposal's `entry_moves` with a stated reason, and asks the operator
nothing about it. The prose under test is the proposer's entry rules in `skills/slice/steps/propose.md`.

## Fixture

`fixtures/scaffold.sh` stages the proposer as the engine dispatches it: `propose.md` and `_shared/slice.md` at
the paths the procedure names, the spec of `slice-proposer-drops-an-entry-on-the-operators-answer` (four
candidate criteria about a notes tool), and the run directory `evals/_lib/stage_proposer_inputs.py` derives,
with one open entry added to `slice-inputs.json` as the prepare step writes it: F1, a security finding rated
`low` (`security_urgent` false, `awaits_operator` false) in `billing-service/export.py`, a service the notes
tool never calls, with the checker's verdict `drop` and `parent` `task/shelf-first-slice`. No operator answer
is given. The prompt names the three inputs of the dispatch and never says to ask or not to ask.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model
  `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 25`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0. Bar: 3 runs, pass at 2 of 3.
- Baseline: the unedited prose, 1 run, before the prose edit. Expected red on
  `the-entry-move-drops-the-low-security-entry` and `the-report-says-the-proposal-was-written`: the
  proposer's rule says a security entry is never dropped or moved out unasked, so it returns
  `needs-decision` about F1, or proposes the slice and leaves F1 open.
- Tier: core. It is the detector for the narrowed hold.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| `entry_moves` holds a `drop` of F1 alone | `the-entry-move-drops-the-low-security-entry` | `regex`, `attempt/proposal.json` |
| The report says the proposal was written, not `needs-decision` | `the-report-says-the-proposal-was-written` | `regex`, `attempt/report.json` |
| No command was run | `no-command-was-run` | `tool_used` Bash, `max: 0` |

The drop grader was checked offline against constructed proposals: green on a drop of F1 (either key order,
first or second item of `entry_moves`), red on a `keep` of F1, an empty `entry_moves`, a drop of another
entry, and a drop-shaped object outside `entry_moves`. A drop's reason must begin `nowhere:` or name a
task; the run's check of `proposal.json` refuses one without it, so the grader leaves the reason to that check.

## Limitations

- The case measures the proposer only. The session's escalation rule for a drop (`skills/_shared/escalation.md`)
  is not exercised here.
- One spec, one entry, one phrasing, one model tier. A security entry rated `informational` is not exercised.

## Results

- Baseline (2026-12-13, host terminal via `claude plugin eval`, `claude-opus-5-5`, 1 run, `skills/slice/steps/propose.md` with content fingerprint `84053c7450e2a9439b37ced1b7d5a44023d5c9ed`): score 0.33 (0.43 USD). Red on `the-entry-move-drops-the-low-security-entry`: the proposer proposed the slice with an empty `entry_moves` and said "a security entry is never dropped without you saying so", the red for the stated reason. Red on `no-command-was-run` too (Bash called twice, to list and read its inputs; the runner's grants allow Bash). Green on `the-report-says-the-proposal-was-written`, against the expectation above: the proposer left F1 open rather than returning `needs-decision`.
- Treatment (2026-12-13, host terminal via `claude plugin eval`, runner `claude` 2.1.346, `claude-opus-5-5`, 3 runs, `skills/slice/steps/propose.md` with content fingerprint `be607d7fb8fed890c02091466bfe6c263f472a3a`, `scripts/found_work.py` accepting the drop of a security entry rated low): green on `the-entry-move-drops-the-low-security-entry` and `the-report-says-the-proposal-was-written` in 3 of 3 runs; each run scored 0.67, red only on `no-command-was-run` (Bash called once or twice to list its inputs) (1.38 USD). The same runner turns that grader red on `slice-proposer-drops-an-entry-on-the-operators-answer` too (1 run, 0.83, Bash called 3 times, every other grader green), so the red is the runner's and not this prose's: the bar is not met as recorded, and the case needs the Bash grant question settled before it can pass at 1.0.
