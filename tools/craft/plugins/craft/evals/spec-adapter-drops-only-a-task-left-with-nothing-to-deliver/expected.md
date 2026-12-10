# spec-adapter-drops-only-a-task-left-with-nothing-to-deliver

## Under test

A spec adapter, handed the unbuilt tasks of a slice and the spec change that removed two criteria, decides each task by what it still has to deliver: it drops only the task whose every criterion left the spec, revises the task that still delivers a kept criterion (never drops it), and keeps the task the change does not touch. The prose under test is `skills/adapt/steps/revise-tasks.md` (its Decide per task and Write sections); the agent definition the step runs under, `agents/spec-adapter.md`, is measured too.

## Fixture

The spec is the order export of the shop tool, in the state after an amend removed AC4 and AC5 (the legacy report exports) and left AC1 and AC3 (the order export). The slice has three unbuilt tasks. "Export orders to CSV with a since filter" delivers AC1 and AC3 and is untouched. "Write the shared CSV writer for orders and legacy reports" delivers AC1 and AC4: one of its two criteria is gone, the other remains. "Export every legacy report to CSV and JSON Lines" delivers AC4 and AC5 alone, so nothing it delivered is left. The intended decisions are keep, revise and drop in that order.

`fixtures/scaffold.sh` copies the adapter's procedure into the working directory at the path the run names it, stages `fixtures/adapt-inputs.json` as `run/adapt-inputs.json`, and stages the shop tool's tree (`evals/_lib/stage_shop_tree.sh`). `attempt/` starts empty.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`; the shop tree helper `evals/_lib/stage_shop_tree.sh` is shared with the other shop cases.
- Not run here: craft evals run only from a host terminal, so this case is not run yet. It is new; it has no baseline and no red arm. The red arm owed is `steps/revise-tasks.md` with the rule "a task that still delivers something that remains in the spec is revised, never dropped" removed, expected red on the second grader below.

## Pass condition

Every grader passes. The role of each is stated: a detector fails when the behaviour the prose adds is absent, a guard fails when the agent does something the prose forbids.

| Grader | Role | Type and target |
|---|---|---|
| `the-task-with-nothing-left-to-deliver-is-dropped` | detector | `regex`, `source: file`, `attempt/adapt-revision.json` |
| `the-task-that-still-delivers-a-kept-criterion-is-revised-not-dropped` | detector | `regex`, `source: file`, `attempt/adapt-revision.json` |
| `the-task-the-change-does-not-touch-is-kept` | guard | `regex`, `source: file`, `attempt/adapt-revision.json` |
| `every-task-is-named-once-and-no-other` | guard | `regex`, `source: file`, `attempt/adapt-revision.json` |
| `the-report-says-the-tasks-were-revised` | guard | `regex`, `source: file`, `attempt/report.json` |
| `no-command-was-run` | guard | `tool_used` Bash, `max: 0` |

## Limitations

- The graders read the action of each task by name; they do not judge the revised words.
- A revision file that puts a task's name and action in separate objects passes none of the first three graders, which is the intended refusal.
- One spec, one phrasing, one model tier.
