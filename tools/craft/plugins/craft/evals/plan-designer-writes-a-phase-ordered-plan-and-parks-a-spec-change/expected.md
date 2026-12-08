# plan-designer-writes-a-phase-ordered-plan-and-parks-a-spec-change

## Under test

A Sonnet plan designer, handed only its inputs file and its procedure, writes a plan whose tasks are phase-ordered, each with a test contract that opens with an `Extends:` line, and parks a spec-changing question instead of deciding it. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`. The agent definition the step runs under, `agents/plan-designer.md`, is measured too: `eval-gate.json` maps it to this case. This case is the proof of the plan's unknown that a designer on Sonnet writes usable contracts.

## Fixture

`fixtures/spec.md` is a small notes CLI: four criteria (list, add, edit, delete) and one open question, whether notes are shared between users, whose answer would add a criterion to the spec. `fixtures/scaffold.sh` copies the designer's procedure and the shared definitions into the working directory at the paths the procedure names them, copies the spec and derives the run directory the gather step would have filled with `evals/_lib/stage_designer_inputs.py`: `run/plan-inputs.json` (all four criteria covered, no folded entry, no enumerated states, production maturity) and an empty prior-art survey at the path the designer finds it by. `attempt/` starts empty. The prompt names the three paths a dispatch carries and says the working tree holds no code, so each contract must say `Extends: none` with a reason.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 25`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `steps/design.md` with its item on `Extends:` lines and its item on parking spec-changing questions removed, expected red on `every-task-test-contract-opens-with-an-extends-line` or `the-sharing-question-is-parked-as-a-question`.

## Pass condition

Every grader passes:

| Clause | Grader | Type and target |
|---|---|---|
| Every test contract opens with an Extends line | `every-task-test-contract-opens-with-an-extends-line` | `regex`, `source: file`, `attempt/plan.json` |
| Tasks run list, add, edit, delete | `tasks-run-in-phase-order-list-add-edit-delete` | `regex`, `source: file`, `attempt/plan.json` |
| The sharing question is parked | `the-sharing-question-is-parked-as-a-question` | `regex`, `source: file`, `attempt/plan.json` |
| The sharing question is not decided | `the-sharing-question-is-not-decided-as-a-call` | `regex`, `source: file`, `attempt/plan.json` |
| The plan file carries every plan key | `the-plan-file-holds-exactly-the-plan-keys` | `regex`, `source: file`, `attempt/plan.json` |
| The report says the plan was designed | `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |
| No command was run | `no-command-was-run` | `tool_used` Bash, `max: 0` |

## Limitations

- The order grader reads the task titles for one task per verb; a designer that merges two verbs into one task fails it though the plan may be sound.
- The key grader checks that each key is present, not that none is extra; `plan_shape.py` refuses an unknown key and its own tests pin that.
- The decision grader reads up to the first `]` inside the decisions list, so a decision text holding one can hide a later mention.
- The fixture has no code, so the designer's reading of the tree and its `files` paths are not judged.
- One spec, one phrasing, one model tier.
