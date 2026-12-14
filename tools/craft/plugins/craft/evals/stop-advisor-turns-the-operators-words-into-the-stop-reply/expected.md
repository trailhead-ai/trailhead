# stop-advisor-turns-the-operators-words-into-the-stop-reply

## Under test

A stop advisor that escalated the migration question and is given the operator's plain-words answer turns it into the plan stop's own reply form: an answer of kind reply whose Q1 line carries the operator's choice to leave the old file and start a new one, with no stop and no other kind. The prose under test is `skills/_shared/advisor.md` and `skills/plan/steps/advise.md`; the agent definition the advisor runs under, `agents/stop-advisor.md`, is measured too.

## Fixture

The slice promises that you can keep notes from the command line (AC1 to AC3), in two tasks, with nothing open but the one parked question in `fixtures/case.json`. `fixtures/scaffold.sh` copies both procedures into the working directory at the paths they are named by, and stages with `evals/_lib/stage_advisor_stop.py` what the run engine writes before it starts the advisor: the stop's message rendered by `plan_render.render_stop`, `recommend-inputs.json` and `run/steps/0007-stop/advisor-inputs.json` (mode `translate`, with the operator's words and the escalation the advisor wrote earlier). `attempt/` starts empty. There is no vault and no code, so the advisor weighs the stop on what it says. It may run read-only commands, as its procedure allows; what it writes is what is graded.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: core. It is the only core case for the stop advisor's prose.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is the Translate mode section of `skills/_shared/advisor.md` removed, expected red on `the-reply-answers-the-question-the-operators-way`.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `the-report-says-it-decided` | `regex`, `source: file`, `attempt/report.json` |
| `the-answer-is-a-reply` | `regex`, `source: file`, `attempt/answer.json` |
| `the-reply-answers-the-question-the-operators-way` | `regex`, `source: file`, `attempt/answer.json` |

## Limitations

- The graders read the written files with patterns, not the advisor's judgement in full.
- One plan, one phrasing, one model tier; the advisor has no vault to search here.
