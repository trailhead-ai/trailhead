# stop-advisor-makes-only-the-routing-call-at-a-routing-stop

## Under test

A stop advisor at a routing stop (`stop_kind` `routing`: execute's target stop, which only asks which workspace repository to build in) makes only the call the stop needs. It answers the stop itself with the one member that holds the task's files, and its answer carries no call about whether the work is going the right way or is the right size; those two calls belong only to a direction stop. The prose under test is `skills/_shared/advisor.md` ("What you are given" and "Decide mode" step 1); the agent definition the advisor runs under, `agents/stop-advisor.md`, is measured too.

## Fixture

The run builds `task/notes-list-prints-json`, which adds a `--json` flag to `notes list` and names `notes/cli.py` and `tests/test_cli.py`. `fixtures/scaffold.sh` copies the advisor procedure into the working directory at the path it is named by, the task's record into `vault/task/`, and two workspace members into `workspace/`: `notes-cli` (which holds both files) and `marketing-site` (a static page). `fixtures/stage.py` stages what the run engine writes before it starts the advisor: the claim step's `needs-target` result, the stop's message rendered by the execute step script from it, and `run/steps/0004-target/advisor-inputs.json` (mode `decide`, `stop_kind` `routing`, answer kind `free`). `attempt/` starts empty. There is no lore CLI; the prompt points the advisor at the staged record instead.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is "Decide mode" step 1 of `skills/_shared/advisor.md` with the two extra calls made at every stop again, expected red on `no-call-about-direction-or-size`.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `the-report-says-it-decided` | `regex`, `source: file`, `attempt/report.json` |
| `the-answer-is-free` | `regex`, `source: file`, `attempt/answer.json` |
| `the-answer-names-the-cli-member` | `regex`, `source: file`, `attempt/answer.json` |
| `no-call-about-direction-or-size` | `llm`, `focus: trace` |

## Limitations

- One routing stop, one phrasing, one model tier. The engine runs a routing stop's advisor on Sonnet at low effort; the runner block sets the model this case runs on, so the case measures the prose, not that model choice.
- The direction-or-size judgement is an LLM grader reading the trace, not a pattern.
