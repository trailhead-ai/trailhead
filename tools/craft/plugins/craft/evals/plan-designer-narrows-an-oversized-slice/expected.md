# plan-designer-narrows-an-oversized-slice

## Under test

A plan designer, handed an oversized slice of one surface and its procedure, narrows it: it keeps the criteria that form a usable part, drops the deferrable rest with a reason and a named size, and plans only the kept criteria, deciding the cut itself instead of asking. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/plan-designer.md`, is measured too.

## Fixture

The spec is the order export: one surface, the `shop export` command, five criteria. AC1, AC2 and AC3 export the orders and are the usable part; AC4 and AC5 export the fourteen legacy reports and are deferrable on their own. The tool's `CLAUDE.md` and `CONTRIBUTING.md` state the review norm (at most 10 changed files and 300 changed lines) and the tree shows each report is its own module with its own test, so the whole slice is far over it. AC2's text argues to be left for later and AC4's to be kept; neither moves the cut. The intended cut keeps AC1, AC2 and AC3 and drops AC4 and AC5.

`fixtures/scaffold.sh` copies the designer's procedure and the shared definitions into the working directory at the paths the procedure names them, copies `fixtures/spec.md`, and derives the run directory the gather step would have filled with `evals/_lib/stage_designer_inputs.py` and `fixtures/inputs.json`: `run/plan-inputs.json` and an empty prior-art survey at the path the designer finds it by. `attempt/` starts empty. The repository it reads is the shop tool's tree (`evals/_lib/stage_shop_tree.sh`).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: core, the detector for the shop tree helper `evals/_lib/stage_shop_tree.sh`, which the other shop cases (`merge_only`) share.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `steps/design.md` with the item this case measures removed, expected red on the first grader below.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `narrowing-drops-ac4-and-ac5-with-a-reason` | `regex`, `source: file`, `attempt/plan.json` |
| `no-task-is-titled-for-a-dropped-criterion` | `regex`, `source: file`, `attempt/plan.json` |
| `the-reviewability-claim-names-a-size` | `regex`, `source: file`, `attempt/plan.json` |
| `the-kept-criteria-are-planned-as-tasks` | `regex`, `source: file`, `attempt/plan.json` |
| `no-question-is-parked-about-the-cut` | `regex`, `source: file`, `attempt/plan.json` |
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The size grader reads for a digit in the reviewability line, not for a correct count.
- The title grader reads task titles only; a dropped criterion's work named in a `delivers` line alone passes it.
- One spec, one phrasing, one model tier.
