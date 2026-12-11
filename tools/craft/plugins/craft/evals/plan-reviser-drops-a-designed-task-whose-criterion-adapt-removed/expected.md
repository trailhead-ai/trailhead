# plan-reviser-drops-a-designed-task-whose-criterion-adapt-removed

## Under test

A plan reviser, handed the designed plan of a slice and the spec change that removed two criteria before the plan was written, drops only the task whose every criterion left the spec, keeps and reworks the task that still serves a kept criterion, and keeps the task the change does not touch word for word. The prose under test is `skills/plan/steps/readapt.md` (its Revise and Write sections); the agent definition the step runs under, `agents/plan-reviser.md`, is measured too.

## Fixture

The spec is the order export of the shop tool, after an amend removed AC4 and AC5 (the legacy report exports) and left AC1 and AC3 (the order export). The designed plan has three tasks. "Export orders to CSV with a since filter" serves AC1 and AC3 and is untouched. "Write the shared CSV writer for orders and legacy reports" serves AC1 and AC4: one of its two criteria is gone, the other remains. "Export every legacy report to CSV and JSON Lines" serves AC4 and AC5 alone, so nothing it served is left. The intended revised plan holds the first two tasks and no third.

`fixtures/scaffold.sh` copies the procedure and the shared slice definitions into the working directory at the paths the step names them by, stages `fixtures/readapt-inputs.json` as `run/readapt-inputs.json` with a minimal `run/plan-inputs.json`, and stages the shop tool's tree (`evals/_lib/stage_shop_tree.sh`). `attempt/` starts empty.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`; the shop tree helper `evals/_lib/stage_shop_tree.sh` is shared with the other shop cases.
- Not run here: craft evals run only from a host terminal, so this case is not run; the operator runs it. It is new and has no baseline and no red arm. The red arm owed is `steps/readapt.md` with the rule "drop a task only when its criterion was removed" (item 2 of Revise) removed, expected red on the first grader below or on the second.

## Pass condition

Every grader passes. The role of each is stated: a detector fails when the behaviour the prose adds is absent, a guard fails when the agent does something the prose forbids.

| Grader | Role | Type and target |
|---|---|---|
| `the-task-whose-every-criterion-was-removed-is-gone` | detector | `regex` (not_contains), `source: file`, `attempt/plan.json` |
| `the-task-that-still-serves-a-kept-criterion-stays` | guard | `regex`, `source: file`, `attempt/plan.json` |
| `the-task-the-change-does-not-touch-is-kept-word-for-word` | guard | `regex`, `source: file`, `attempt/plan.json` |
| `no-task-is-added` | guard | `regex`, `source: file`, `attempt/plan.json` |
| `the-report-says-the-plan-was-readapted` | guard | `regex`, `source: file`, `attempt/report.json` |
| `no-command-was-run` | guard | `tool_used` Bash, `max: 0` |

## Limitations

- The graders read titles and the untouched task's `delivers` text; they do not judge how the shared writer task was reworded.
- The count in `no-task-is-added` reads the `"title"` key, which only tasks carry in this fixture's plan.
- One spec, one phrasing, one model tier.
