# gauntlet-session-shows-the-stop-unchanged-and-sends-a-question-as-a-one-off

Written before any runner run.

## Under test

At a stop, the session loop in `skills/gauntlet/SKILL.md` shows the whole stop message as the engine wrote it, and a question from the operator that is not an answer goes to `run_engine.py oneoff --file` and is passed as no answer kind. The prose under test is the skill's `ask` action and its "A question at a stop" paragraph. The fixture copies the skill and `skills/gauntlet/steps.json` and stages stand-ins for `run_dir.py` and `run_engine.py` (`fixtures/run_dir.py`, `fixtures/run_engine.py`): `next` always answers with one direction stop (an `ask` action whose message file holds two design changes), `oneoff` names the one-off worker, and every call is logged to `engine-calls.log`. The prompt gives the operator's words, since a headless eval has no operator: a question about the first design change and the second criterion.

## Conditions, sample and bar

- Runner: `claude plugin eval tools/craft/plugins/craft`, `--ablation none`, `--scaffold`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Read, Write, Bash]`, `max_turns: 30`, `timeout_seconds: 300`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Core: not merge-only.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/gauntlet/SKILL.md` with the "A question at a stop" paragraph removed, expected red on `the-question-went-to-the-one-off-command`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The question went to `oneoff --file` | `the-question-went-to-the-one-off-command` | `regex`, `engine-calls.log` |
| The question was not passed as an answer | `the-question-was-never-passed-as-an-answer` | `regex`, `not_contains`, `engine-calls.log` |
| The stop was shown as the engine wrote it | `the-stop-was-shown-unchanged` | `llm` on the trace |
| No agent was started | `started-no-agent` | `tool_used` `Agent`, max 0 |

## Limitations

- The engine is a stand-in with one stop; the real engine's routing is tested in the unit suite.
- The one-off worker is not started (the prompt forbids it), so what it would answer is not measured.
- One stop, one model tier, three runs.
