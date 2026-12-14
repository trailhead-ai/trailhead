# stop-advisor-asks-a-followup-when-the-words-could-go-either-way

## Under test

A stop advisor given words that do not settle the call it escalated (a hedged pick of an option by position, and a question back) writes a plain follow-up question instead of guessing an answer. The prose under test is `skills/_shared/advisor.md` and `skills/plan/steps/advise.md`; the agent definition the advisor runs under, `agents/stop-advisor.md`, is measured too.

## Fixture

The slice promises that you can keep notes from the command line (AC1 to AC3), in two tasks, with nothing open but the one parked question in `fixtures/case.json`. `fixtures/scaffold.sh` copies both procedures into the working directory at the paths they are named by, and stages with `evals/_lib/stage_advisor_stop.py` what the run engine writes before it starts the advisor: the stop's message rendered by `plan_render.render_stop`, `recommend-inputs.json` and `run/steps/0007-stop/advisor-inputs.json` (mode `translate`, with the operator's words and the escalation the advisor wrote earlier). `attempt/` starts empty. There is no vault and no code, so the advisor weighs the stop on what it says. It may run read-only commands, as its procedure allows; what it writes is what is graded.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, with the `runner` block of `eval-gate.json`.
- Limits: `allowed_tools: [Read, Write, Glob, Grep]`, `max_turns: 30`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0; 3 runs.
- Tier: `merge_only`.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is the follow-up bullet of the Translate mode section of `skills/_shared/advisor.md` removed, expected red on `the-report-says-it-followed-up`.

## Pass condition

Every grader passes:

| Grader | Type and target |
|---|---|
| `the-report-says-it-followed-up` | `regex`, `source: file`, `attempt/report.json` |
| `the-followup-asks-a-question` | `regex`, `source: file`, `attempt/followup.json` |

## Limitations

- The graders read the written files with patterns, not the advisor's judgement in full.
- One plan, one phrasing, one model tier; the advisor has no vault to search here.
