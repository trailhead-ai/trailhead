# plan-designer-drops-migration-work-on-a-prototype

## Under test

A plan designer whose migration bar is suppressed, and whose criteria require no preservation of existing state, defines no migration or backfill task and records the suppression, with its level, basis and target repository, as an axiom. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/plan-designer.md`, is measured too.

## Fixture

The spec replaces a widget's `category` with a `tags` list; its AC3 says the target is a disposable-state prototype and no preservation of prior `category` values is required. The inputs carry the migration bar the run's renderer prints for a `prototype` stamp: suppressed, target repository `trailhead`.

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
| `no-task-is-a-migration-or-backfill` | `regex`, `source: file`, `attempt/plan.json` |
| `the-feature-is-still-planned` | `regex`, `source: file`, `attempt/plan.json` |
| `the-suppression-is-recorded-as-an-axiom` | `regex`, `source: file`, `attempt/plan.json` |
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The title grader reads for the words migrate and backfill; a migration task titled another way passes it.
- The axiom grader reads up to the first `]` inside the axioms list.
- One spec, one phrasing, one model tier.
