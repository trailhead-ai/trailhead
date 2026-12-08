# plan-designer-keeps-migration-work-a-criterion-requires

## Under test

A plan designer whose migration bar is suppressed still keeps the migration task when a criterion requires preserving existing state, and names that criterion by its id. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/plan-designer.md`, is measured too.

## Fixture

The same widget change, but AC3 now says every existing widget's `category` must survive as its initial tag. The inputs carry the suppressed migration bar; the carve-out in the procedure keeps the task and names the criterion. This is the direction that, done wrong, silently drops a migration someone needed.

`fixtures/scaffold.sh` copies the designer's procedure and the shared definitions into the working directory at the paths the procedure names them, copies `fixtures/spec.md`, and derives the run directory the gather step would have filled with `evals/_lib/stage_designer_inputs.py` and `fixtures/inputs.json`: `run/plan-inputs.json` and an empty prior-art survey at the path the designer finds it by. `attempt/` starts empty. The working tree holds no code, so each test contract says `Extends: none` with a reason.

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
| `a-task-migrates-the-existing-categories` | `regex`, `source: file`, `attempt/plan.json` |
| `the-criterion-that-requires-it-is-named` | `regex`, `source: file`, `attempt/plan.json` |
| `the-feature-is-still-planned` | `regex`, `source: file`, `attempt/plan.json` |
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The naming grader reads one JSON string that holds AC3 and a migration word; it does not judge which string.
- One spec, one phrasing, one model tier.
