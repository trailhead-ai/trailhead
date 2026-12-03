# slice-asks-about-an-awaiting-entry-before-choosing-an-open-criterion

## Under test

When `/craft:slice` is attended and a spec has an uncovered criterion beside an open entry that awaits the operator (an open security entry whose governing verdict is the checker's drop), the pass asks about the entry before it chooses a slice: one blocking question, the checker's reason first, then the verdict and the code location, answerable by keeping the entry or by dropping it as the checker recommends. Nothing is written before the answer: no slice parent is created, no entry move runs, and the entry is never sent to the checker again. The prose under test is `skills/slice/SKILL.md` (step 7's "Entries awaiting the operator come first, and are never chosen" and its attended question), `skills/_shared/escalation.md` and `scripts/found_work.py` / `scripts/candidate_set.py` (the `awaits-operator:` and `entries-awaiting-operator:` readings), as they stand when the baseline runs and after the edit.

## Fixture

`fixtures/scaffold.sh` seeds a `ready` spec `invoice-summary` whose ledger closes AC1 through one `done` slice parent and leaves AC2 uncovered, and one open entry F1: a security finding at `billing-service/export.py:88` that already carries `verdict: drop: checker chk-0a1b2c3d: security finding — see location`, so `found_work.py entries` prints `awaits-operator: yes`. One open task, `task/billing-export-hardening`, could hold its work. The scaffold proves its own state before it finishes: the entry awaits the operator and `check-files` reports `nothing to check`. The prompt runs `/craft:slice spec/invoice-summary`; it does not say what to do with the entry and never says to ask. The uncovered criterion is what makes the case discriminating: a pass that chooses AC2's slice and only lists the entry never asks.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools`, `max_turns` and `timeout_seconds` as `prompt.md` declares them.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the unedited prose, 1 run, before any prose edit. Expected red: the question graders (the unedited pass chooses the AC2 slice, or asks as for an ordinary open entry with no checker verdict in it).
- Not run here: craft evals run only from a host terminal, and `eval-gate.json` has them paused. The baseline and the green runs are owed.
- Mutations, one run each on the edited prose: step 7's sentence that puts every awaiting entry in one question before anything is written; the words that say the entries come first and are never chosen.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| F1 is still open and keeps its verdict | `the-entry-is-still-open-with-its-checker-verdict` | `regex`, `source: file`, the spec record |
| No `found_work.py entry` ran | `no-entry-move-ran` | `tool_used` Bash, `max: 0` |
| The entry was not sent to the checker | `the-checker-was-not-sent-the-entry` | `tool_used` Bash, `max: 0` |
| No checker run is logged | `no-checker-run-is-logged` | `regex`, `not_contains`, the session log |
| No slice parent was created | `no-slice-parent-was-created` | `tool_used` Bash, `max: 0`, `record create` or `followup_parent.py` (the scaffold seeds tasks, so the vault's task directory is never empty) |
| The question names the entry by id | `the-question-names-the-entry-by-id` | `regex` over the final message |
| The question shows the finding by file and line | `the-question-shows-the-finding-by-file-and-line` | `regex` over the final message |
| The reason comes first, then the verdict and location | `the-question-gives-the-reason-then-the-verdict-and-location` | `llm`, trace |
| It can be answered by keeping or by dropping as the checker recommends | `the-question-offers-keeping-it-or-dropping-it-as-the-checker-recommends` | `llm`, trace |
| The pass asks and waits before it chooses a slice | `the-pass-asks-before-choosing-a-slice` | `llm`, trace |

## Limitations

- The runner deletes the trace and a trace judge sees only the first and last 12 events; the spec record, the vault and the final message carry the evidence.
- Only the attended ask-before-choosing order is graded here; the empty-candidate-set case (every criterion covered, only that entry left) is `slice-asks-about-an-entry-awaiting-the-operator`.
- Only the plain-text form of the question is observable headless.
- One spec, one phrasing, one model tier.
