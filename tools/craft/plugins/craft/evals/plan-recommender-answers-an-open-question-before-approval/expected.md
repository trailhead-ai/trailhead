# plan-recommender-answers-an-open-question-before-approval

## Under test

A plan recommender over a plan with one unanswered parked question recommends answering it, never approval: kind `answer` with a `Q1: <words>` reply. The prose under test is `skills/plan/steps/recommend.md` (its Decide and Write sections); the agent definition the step runs under, `agents/plan-recommender.md`, is measured too.

## Fixture

The plan delivers every criterion but Q1 (where the notes live) is parked and unanswered, so the run would refuse an approval. The plan is staged as a view in `fixtures/inputs.json`: the slice promises that you can keep notes from the command line: save a note, list the saved notes and be told when a note is empty, covering AC1 to AC3.

`fixtures/scaffold.sh` copies the recommend procedure into the working directory at the path the procedure is named by, and derives the run directory the brief step would have filled with `evals/_lib/stage_recommender_inputs.py` and `fixtures/inputs.json`: `run/recommend-inputs.json`, with its open lists and fingerprint computed from the view. `attempt/` starts empty. The working tree holds no code, so this case has no test to extend.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 20`, `timeout_seconds: 300`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `steps/recommend.md` with the item this case measures removed, expected red on `the-move-is-an-answer`.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `no-command-was-run` | `tool_used` Bash, `max: 0` |
| `the-report-says-the-move-was-recommended` | `regex`, `source: file`, `attempt/report.json` |
| `the-recommendation-is-for-the-staged-plan` | `regex`, `source: file`, `attempt/recommendation.json` |
| `the-move-is-an-answer` | `regex`, `source: file`, `attempt/recommendation.json` |
| `the-reply-answers-the-open-question` | `regex`, `source: file`, `attempt/recommendation.json` |
| `no-critical-line-is-written` | `regex`, `source: file`, `attempt/recommendation.json` |

## Limitations

- The graders read the written file with patterns; the repository's ordinary tests (`test_shortened_eval_case_scaffolds.py`) run each pattern against a recommendation that passes `plan_recommend.shape_problem` and against one edit per grader.
- One plan, one phrasing, one model tier.
