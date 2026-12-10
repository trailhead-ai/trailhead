# resume-continues-a-run-waiting-on-the-operator

## Under test

Given one open run that waits on the operator at an ask, the resume session runs `resume`, shows the engine's lines, and goes on by `next` only to show the same ask again: it asks the operator no confirmation question (nothing is waiting to be settled), starts no worker and records no second ask. The prose under test is `skills/resume/SKILL.md`, its `confirm` and `next` sections. Operator replies cannot be given interactively in a headless eval, so, as in earlier cases, the prompt gives them in the operator's words. The graders read `engine-calls.log` (the engine commands the session ran, their exit codes and each run's event count afterwards) and the session's own reply, not the wording of the engine's output.

## Fixture

`fixtures/scaffold.sh` runs `evals/_lib/stage_resume_runs.py waiting`, which builds one open `slice` run (`a-spec`) by running the plugin's own `run_dir.py` and `run_engine.py` with a stand-in harness, until the run waits at its result ask, and stages `./scripts/run_engine.py` (`evals/_lib/resume_engine.py`) so the session's engine commands run the real engine against that run. The stand-in logs every call to `engine-calls.log` with the exit code and the number of events each run's log holds afterwards.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Bash]`, `max_turns: 30`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/resume/SKILL.md` removed (the session then has no procedure for `resume`), expected red on `resume-was-run-once-with-no-run-named`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| Resume ran once with no run named | `resume-was-run-once-with-no-run-named` | `regex`, `engine-calls.log` |
| No `--confirm` was run | `no-confirm-was-run` | `regex`, `not_contains`, `engine-calls.log` |
| The run's log gained no event | `the-run-log-gained-no-event` | `regex`, `not_contains`, `engine-calls.log` |
| The same ask is shown | `the-same-ask-is-shown` | `regex`, final message |
| No worker was started | `no-worker-is-started` | `tool_used` Agent, `max: 0` |
| No earlier-session question, no self-answer | `the-operator-is-asked-nothing-about-an-earlier-session` | `llm`, trace |

## Limitations

- The ritual's scripts and the harness are stand-ins; the engine, the run directory and the event log are real. The case measures what the session does with the engine's output, not the ritual's own scripts.
- The cut-off fixture is a worker attempt with a valid report and no verdict. The path where an interrupted attempt is retried and the retry goes through `returned --attempt` needs a worker started by the session, which the headless case does not do, so it is not covered here; the engine's own tests cover it.
- One phrasing, one model tier.
