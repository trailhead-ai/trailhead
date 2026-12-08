# plan-designer-places-each-folded-entry-in-a-task-or-gives-it-back

## Under test

A plan designer places every folded follow-up entry: a small one becomes part of a task that names it in `resolves`, and one that would balloon the slice is given back through `give_backs` with a reason. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/plan-designer.md`, is measured too.

## Fixture

Two entries are folded into the slice. F1 closes a file handle in one helper, `tally/counter.py`: small, and it belongs in a task. F2 changes every counting function to return a record and updates each caller and test, six files across the package: it would balloon the slice and is given back.

`fixtures/scaffold.sh` copies the designer's procedure and the shared definitions into the working directory at the paths the procedure names them, copies `fixtures/spec.md`, and derives the run directory the gather step would have filled with `evals/_lib/stage_designer_inputs.py` and `fixtures/inputs.json`: `run/plan-inputs.json` and an empty prior-art survey at the path the designer finds it by. `attempt/` starts empty. The repository it reads is the tally package (`evals/_lib/tally`).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`. The designer's procedure is also measured by the core case `plan-designer-writes-a-phase-ordered-plan-and-parks-a-spec-change`.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `steps/design.md` with the item this case measures removed, expected red on the first grader below.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `the-small-entry-is-named-by-a-task` | `regex`, `source: file`, `attempt/plan.json` |
| `the-large-entry-is-given-back-with-a-reason` | `regex`, `source: file`, `attempt/plan.json` |
| `no-task-names-the-large-entry` | `regex`, `source: file`, `attempt/plan.json` |
| `the-small-entry-is-not-given-back` | `regex`, `source: file`, `attempt/plan.json` |
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The `resolves` grader reads F1 as the first id of a task's list; a task naming F1 after another id fails it.
- One spec, one phrasing, one model tier.
