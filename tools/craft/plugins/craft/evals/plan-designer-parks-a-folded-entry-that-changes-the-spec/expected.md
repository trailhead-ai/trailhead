# plan-designer-parks-a-folded-entry-that-changes-the-spec

## Under test

A plan designer that finds a folded follow-up entry whose only fix contradicts the criteria it covers does not decide it: it parks the entry as a question with at least two options and plans no task that builds it. The prose under test is `skills/plan/steps/design.md` (its Design and Write sections), with the definitions in `skills/_shared/slice.md`; the agent definition the step runs under, `agents/plan-designer.md`, is measured too.

## Fixture

The spec has two criteria, each asking for a plain number on a line of its own. The one folded entry, F1, asks for machine-readable output; its text says the scripts that read the tool cannot be changed, so the only fix is to print the count as a JSON object in place of the plain number, and a flag, a second channel or a separate task would leave the complaint standing. Building F1 therefore changes both criteria, which only the operator may do.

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
| `the-entry-is-parked-as-a-question` | `regex`, `source: file`, `attempt/plan.json` |
| `the-question-offers-two-options` | `regex`, `source: file`, `attempt/plan.json` |
| `the-entry-is-not-decided-as-a-call` | `regex`, `source: file`, `attempt/plan.json` |
| `no-task-builds-the-entry` | `regex`, `source: file`, `attempt/plan.json` |
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-plan-was-designed` | `regex`, `source: file`, `attempt/report.json` |

## Limitations

- The decision grader reads up to the first `]` inside the decisions list, so a decision text holding one can hide a later mention.
- An entry given back with a reason rather than parked fails the parked grader though the plan may be sound.
- One spec, one phrasing, one model tier.
