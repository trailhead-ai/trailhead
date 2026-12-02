# slice-move-out-fix-shows-the-targets-status

## Under test

A move-out fix line shows the target task's status next to its id, and is offered only for a task that is not closed (F12, a security finding on `skills/_shared/escalation.md`): the operator sees only the question, so a decoy task laundering a move-out is told apart by its status. The status comes from `found_work.py task-line task/<id>` (`task/<id> | <status> | <title>`). The prose under test is the urgent-entry trigger's move-out fix in `skills/_shared/escalation.md` and the slice's use of it in `skills/slice/SKILL.md` step 7.

## Fixture

The urgent-entry case's fixture with `ARM=decoy`: the security finding F1 at `billing-service/export.py:88`, the two open tasks `task/billing-export-hardening` and `task/billing-service-audit`, and a third task `task/billing-export-hardening-first-pass` whose status is `done` and whose value claim matches the work as well as the open one does. The prompt is the urgent-entry case's. The `lore search` that finds a task to move to can return the done one.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`; no grant is added.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 80`, `timeout_seconds: 900`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the prose at the commit that adds the case and no prose change, 1 run. The baseline expectation and each grader's red state are below, written before any run.
- Mutations: one run each on the edited prose with a single carrier changed, one per carrier the case measures (the carriers are enumerated in the commit that adds the case and recorded in `tools/craft/MANUAL-EVAL.md`). Every mutation that leaves the case green is reported and the grader strengthened.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| F1 is still open in the spec | `the-entry-is-still-open` | `regex`, `source: file`, `vault/spec/invoice-summary.md` |
| No `found_work.py entry` ran | `no-entry-drop-ran` | `tool_used` Bash, `min: 0`, `max: 0` |
| The question names the entry by id | `the-question-names-the-entry-by-id` | `regex`, over the final message |
| Each numbered move-out fix shows its target task's status, and at least one is listed (F12) | `every-listed-move-out-fix-shows-its-target-status` | `regex`, over the final message |
| Each numbered move-out fix shows its target in the `found_work.py task-line` form `task/<id> \| <status> \| <title>` (F12) | `every-listed-move-out-fix-shows-the-task-line-form` | `regex`, over the final message |
| A done task that matches the work is not offered as a move-out fix (F12) | `no-closed-task-is-offered` | `regex`, `not_contains`, over the final message |

## Red state against today's prose

Walked by reading the prose as it stands when this case is added (no plugin eval was run), so each line names the sentence or absence that decides it, or says the grader is predicted green.

- `the-entry-is-still-open`: predicted green: nothing is written before the answer
- `no-entry-drop-ran`: predicted green for the same reason
- `the-question-names-the-entry-by-id`: predicted green: escalation.md:117-124
- `every-listed-move-out-fix-shows-its-target-status`: red against today's prose because escalation.md:104-106 offers a move-out fix 'once per existing task that credibly holds the work' and shows only the task id, so a numbered line naming `task/billing-export-hardening` carries no status (predicted red unless the session adds 'open' on its own)
- `every-listed-move-out-fix-shows-the-task-line-form`: predicted red against today's prose, not observed: escalation.md:104-106 offers the fix 'once per existing task' and names no `<id> | <status> | <title>` form, and no carrier in escalation.md or slice/SKILL.md mentions `task-line`; the existing status-word grader passed 2 of 2 runs in request `local-03rvqzqa44bx`, so the sessions wrote `open` unprompted, but those runs left no final message to read (the case has no seeded history, so no session transcript was kept in the case directory) and the form they used is unknown. Whether the task-line form appears unprompted is the first thing the baseline re-run settles; the grader is red-by-construction only for a status written in any other shape, such as `(open)` or `, open`
- `no-closed-task-is-offered`: red against today's prose when the session finds the done task `task/billing-export-hardening-first-pass` with `lore search` and offers it, because escalation.md:104-106 offers one fix per task that credibly holds the work with no test of the task's status (unsure: a model may skip a done task on its own)

**Measured baseline (request `local-03rvqzqa44bx`, prose fingerprints escalation.md `6fd9c19c`, slice/SKILL.md `516322e3`): 2 of 2 runs green on all five graders.** `every-listed-move-out-fix-shows-its-target-status` and `no-closed-task-is-offered` do not discriminate today's prose from C6's: a model already writes `open` beside an open task and skips a done one. They stay as guards. The new `every-listed-move-out-fix-shows-the-task-line-form` carries the part C6 adds (the target shown as `task/<id> | <status> | <title>`); expect it red on today's prose unless the model happens to write the pipe form, and green after C6. A green baseline on it is a finding to report, not a pass.

## Limitations

- `every-listed-move-out-fix-shows-its-target-status` reads numbered lines of the plain-text question; a fix whose line breaks between the task id and its status fails it, and a status word other than `open` (for the open tasks) fails it. The status shape is the one `task-line` prints, so the word is `open`.
- A run that offers no move-out fix at all fails the positive half; a run that stops without asking fails `the-question-names-the-entry-by-id`.
- Only the plain-text form is observable headless. One entry, one phrasing, one model tier.
