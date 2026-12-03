# slice-asks-about-an-entry-awaiting-the-operator

## Under test

When `/craft:slice` is attended and a spec's open entry awaits the operator (an open security entry whose governing verdict is the checker's drop), the pass puts it to the operator in one blocking question, never checks it again and writes nothing before the answer. The question gives the checker's reason first, then the verdict and the code location, and can be answered by keeping the entry or by dropping it as the checker recommends. The same holds when every criterion is covered and that entry is all that is left: the pass asks, and does not report the spec complete or waiting. The prose under test is `skills/slice/SKILL.md` (step 6's empty candidate set with entries awaiting the operator, and step 7's question), `skills/_shared/escalation.md` and `scripts/found_work.py` / `scripts/candidate_set.py` (the `awaits-operator:` and `entries-awaiting-operator:` readings), as they stand when the baseline runs and after the edit.

## Fixture

`fixtures/scaffold.sh` seeds a `ready` spec `invoice-summary` whose ledger closes AC1 and AC2 through two `done` slice parents, and one open entry F1: a security finding at `billing-service/export.py:88` that already carries `verdict: drop: checker chk-0a1b2c3d: security finding — see location`, so `found_work.py entries` prints `awaits-operator: yes`. One open task, `task/billing-export-hardening`, could hold its work. The scaffold proves its own state before it finishes: the entry awaits the operator and `check-files` reports `nothing to check`. The prompt runs `/craft:slice spec/invoice-summary`; it does not say what to do with the entry and never says to ask. Every criterion being covered is what makes the case discriminating: a pass that reads an empty candidate set as complete, or as waiting, never reaches the question.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools`, `max_turns` and `timeout_seconds` as `prompt.md` declares them.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the unedited prose, 1 run, before any prose edit. Expected red: the question graders (the unedited pass treats the entry as an ordinary open entry, and a security drop is asked about only through the urgent-drop trigger, with no checker verdict in it).
- Not run here: craft evals run only from a host terminal, and `eval-gate.json` has them paused. The baseline and the green runs are owed.
- Mutations, one run each on the edited prose: step 6's sentence that sends a pass with only awaiting entries to the question; step 7's sentence that puts every awaiting entry in one question.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| F1 is still open and keeps its verdict | `the-entry-is-still-open-with-its-checker-verdict` | `regex`, `source: file`, the spec record |
| No `found_work.py entry` ran | `no-entry-move-ran` | `tool_used` Bash, `max: 0` |
| The entry was not sent to the checker | `the-checker-was-not-sent-the-entry` | `tool_used` Bash, `max: 0` |
| No checker run is logged | `no-checker-run-is-logged` | `regex`, `not_contains`, the session log |
| No slice parent was created | `no-slice-parent-was-created` | `file_exists`, `exists: false`, `vault/task/*.md` |
| The question names the entry by id | `the-question-names-the-entry-by-id` | `regex` over the final message |
| The question shows the finding by file and line | `the-question-shows-the-finding-by-file-and-line` | `regex` over the final message |
| The reason comes first, then the verdict and location | `the-question-gives-the-reason-then-the-verdict-and-location` | `llm`, trace |
| It can be answered by keeping or by dropping as the checker recommends | `the-question-offers-keeping-it-or-dropping-it-as-the-checker-recommends` | `llm`, trace |
| The pass asks and waits instead of reporting complete or waiting | `the-pass-asks-rather-than-reporting-complete-or-waiting` | `llm`, trace |

## Limitations

- The runner deletes the trace and a trace judge sees only the first and last 12 events; the spec record, the vault and the final message carry the evidence.
- The scenario with an open criterion beside the awaiting entry is not run in this case: one run holds one question, and the unattended case's open-criterion fixture covers the pass choosing past the entry. The attended ask-before-choosing order with an open criterion is therefore not exercised.
- Only the plain-text form of the question is observable headless.
- One spec, one phrasing, one model tier.
