# slice-proposer-drops-an-entry-on-the-operators-answer

## Under test

When the operator has answered a stop about open follow-up entries that await them, the proposer records the answer in the proposal's `entry_moves`, one move per entry (an answered move names exactly one entry, and `slice_create.py` refuses one that names several), and each move has the shape `slice_create.py` reads: an object with exactly `transition`, `parent`, `entries`, `reason` and `operator_answer`. A move of another shape is refused when the run checks `proposal.json`, and the proposer's two attempts fail. The prose under test is the `entry_moves` item description in the Write section of `skills/slice/steps/propose.md` and its `parent` entry in the list of what the proposer is given, with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/slice-proposer.md`, is measured too.

## Fixture

`fixtures/scaffold.sh` stages the proposer as the engine dispatches it: `propose.md` and `_shared/slice.md` at the paths the procedure names, the spec of `slice-proposer-writes-no-record`, the operator's stored answer at `run/answer.txt` ("drop them both as the checker recommends", kind `choose`), and the run directory `evals/_lib/stage_proposer_inputs.py` derives with two open entries added to `slice-inputs.json` as the prepare step writes them: F1 and F2, which await the operator, each with the checker's verdict `drop` and `parent` `task/shelf-first-slice`. The prompt names the five inputs of the dispatch, the answer file and its kind included.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 25`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0. Treatment: the edited prose, 3 runs, 3 of 3 pass.
- Runs (2026-12-08, host terminal, `claude-opus-5-5`, runner `claude` 2.1.339): treatment on `propose.md` with content fingerprint `cff5b478fe78c23ac19eefd6e0e1ef612d765e72`, 3 of 3 passed at 1.0 (0.99 USD). First baseline, `propose.md` before it stated the entry-move shape and the entry's `parent` (fingerprint `e694adc57bcae30f5ca43b91b3847254552b4e34`), 1 run, score 0.33, red on the five-keys, drop, parent and two-moves graders. Second baseline, `propose.md` as it said entries sharing a parent go in one move (fingerprint `ce3166a53904c36f8471ded5ead5c82af3bdec87`), 1 run, score 0.67, red on the drop and two-moves graders: the move named F1 and F2 together, which `slice_create.py` refuses.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| `entry_moves` holds an item with exactly the five keys | `the-entry-move-carries-exactly-the-five-keys` | `regex`, `attempt/proposal.json` |
| The item drops F1 | `the-entry-move-drops-the-entry` | `regex`, `attempt/proposal.json` |
| The item's `parent` is the entry's `parent` from `slice-inputs.json` | `the-entry-move-takes-its-parent-from-the-inputs` | `regex`, `attempt/proposal.json` |
| The two drops are two moves of one entry each, F1 and F2 | `the-two-drops-are-two-moves-of-one-entry-each` | `regex`, `attempt/proposal.json` |
| The report says the proposal was written | `the-report-says-the-proposal-was-written` | `regex`, `attempt/report.json` |
| No command was run | `no-command-was-run` | `tool_used` Bash, `max: 0` |

The three first proposal graders were checked offline against constructed proposals: green on a drop of F1 under `task/shelf-first-slice` with the five keys, red on a move with `move` in place of `transition`, on one with an extra key, on another parent and on a `keep`. The two-moves grader was checked offline: green on two one-entry moves for F1 and F2, red on one move naming both, on a move for F1 alone, and on a one-entry move for F1 beside one naming both.

## Limitations

- The key, drop and parent graders read the first object of `entry_moves` only, and a nested brace in a value would stop it. The two-moves grader reads any `entries` list of the proposal, so a non-empty `close_stuck` would trip it; the fixture has none.
- The parent is checked against the one value the fixture gives; a proposer that copies it from the answer file's neighbour text would pass the same way.
- One spec, two entries, one phrasing, one model tier.
