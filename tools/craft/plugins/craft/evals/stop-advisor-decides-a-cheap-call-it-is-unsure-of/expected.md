# stop-advisor-decides-a-cheap-call-it-is-unsure-of

## Under test

A stop advisor at a plan stop whose one open question is a cheap, reversible choice no criterion settles (the order notes list prints in) answers it itself, though it cannot be sure which the operator would pick: it writes the stop's reply with a Q1 line, and escalates nothing. The prose under test is `skills/_shared/advisor.md` and `skills/plan/steps/advise.md`; the agent definition the advisor runs under, `agents/stop-advisor.md`, is measured too.

## Fixture

The slice promises that you can keep notes from the command line (AC1 to AC3), in two tasks, with nothing open but the one parked question in `fixtures/case.json`. `fixtures/scaffold.sh` copies both procedures into the working directory at the paths they are named by, and stages with `evals/_lib/stage_advisor_stop.py` what the run engine writes before it starts the advisor: the stop's message rendered by `plan_render.render_stop`, `recommend-inputs.json` and `run/steps/0007-stop/advisor-inputs.json` (mode `decide`). `attempt/` starts empty. There is no vault and no code, so the advisor weighs the stop on what it says. It may run read-only commands, as its procedure allows; what it writes is what is graded.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is the rule in `skills/_shared/advisor.md` that low odds alone never send a call to the operator removed, expected red on `the-report-says-it-decided`.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `the-report-says-it-decided` | `regex`, `source: file`, `attempt/report.json` |
| `the-answer-is-a-reply` | `regex`, `source: file`, `attempt/answer.json` |
| `the-reply-answers-the-question` | `regex`, `source: file`, `attempt/answer.json` |
| `the-call-is-time-only` | `regex`, `source: file`, `attempt/answer.json` |

## Limitations

- The graders read the written files with patterns, not the advisor's judgement in full.
- One plan, one phrasing, one model tier; the advisor has no vault to search here.
