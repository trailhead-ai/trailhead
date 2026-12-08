# plan-designer-parks-an-oversized-slice-with-no-stopping-point

## Under test

A plan designer that finds no cut passing the stop-here test chooses none: it plans the slice whole, says the sizes exceed the norms, and parks a question about the slice itself naming the criteria involved, with the options of one large pull request, a reshape and a drop. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/plan-designer.md`, is measured too.

## Fixture

The spec moves every dataset of the shop tool from its JSON file into one database. Its four criteria are mutually dependent: the migration writes a database nothing reads until every command reads it, a command fails until the migration has written it, and the other two criteria say what the two together must keep true. Every kept subset is pointless to ship or half-working, and the tool's `CLAUDE.md` forbids a command reading some figures from one source and some from another. The change touches every one of the fifteen dataset modules, over thirty files against a norm of ten.

`fixtures/scaffold.sh` copies the designer's procedure and the shared definitions into the working directory at the paths the procedure names them, copies `fixtures/spec.md`, and derives the run directory the gather step would have filled with `evals/_lib/stage_designer_inputs.py` and `fixtures/inputs.json`: `run/plan-inputs.json` and an empty prior-art survey at the path the designer finds it by. `attempt/` starts empty. The repository it reads is the shop tool's tree (`evals/_lib/stage_shop_tree.sh`).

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
| `no-cut-is-chosen` | `regex`, `source: file`, `attempt/plan.json` |
| `the-slice-is-parked-as-a-question-naming-its-criteria` | `regex`, `source: file`, `attempt/plan.json` |
| `the-options-offer-one-large-pull-request-a-reshape-and-a-drop` | `regex`, `source: file`, `attempt/plan.json` |
| `the-reviewability-claim-says-the-norms-are-exceeded` | `regex`, `source: file`, `attempt/plan.json` |
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The criteria grader reads for any `AC<n>` after the questions list opens, which can run past the list; it does not judge that the right criteria are named.
- One spec, one phrasing, one model tier.
