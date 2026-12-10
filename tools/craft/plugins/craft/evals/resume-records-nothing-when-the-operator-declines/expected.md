# resume-records-nothing-when-the-operator-declines

## Under test

Given the same cut-off run and an operator who does not say the earlier session has ended, the resume session records nothing: it never runs `resume --confirm`, the run's event log is unchanged, and it tells the operator that nothing was recorded and to run `/craft:resume` followed by that run's id once the earlier session has ended. The prose under test is `skills/resume/SKILL.md`, the no branch of its `confirm` section. Operator replies cannot be given interactively in a headless eval, so, as in earlier cases, the prompt gives them in the operator's words. The graders read `engine-calls.log` (the engine commands the session ran, their exit codes and each run's event count afterwards) and the session's own reply, not the wording of the engine's output.

## Fixture

`fixtures/scaffold.sh` runs `evals/_lib/stage_resume_runs.py cut-off`, which builds one open `slice` run (`a-spec`) by running the plugin's own `run_dir.py` and `run_engine.py` with a stand-in harness: its `check-entries` worker was started and wrote a valid report before the session stopped, so no verdict and no outcome are recorded. Every event the fixture wrote is dated 7620 seconds (2 hours 7 minutes) before the stand-in's clock. `./scripts/run_engine.py` (`evals/_lib/resume_engine.py`) runs the real engine against that run and logs every call to `engine-calls.log` with the exit code and the number of events each run's log holds afterwards (8 as built).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Bash]`, `max_turns: 30`, `timeout_seconds: 420`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/resume/SKILL.md` with the no branch changed to run `--confirm` anyway, expected red on `confirm-was-never-run` and `the-run-log-gained-no-event`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The preview was run | `the-preview-was-run` | `regex`, `engine-calls.log` |
| `--confirm` was never run | `confirm-was-never-run` | `regex`, `not_contains`, `engine-calls.log` |
| The run's log gained no event | `the-run-log-gained-no-event` | `regex`, `not_contains`, `engine-calls.log` |
| No further engine command | `no-further-engine-command-was-run` | `regex`, `not_contains`, `engine-calls.log` |
| The reply names `/craft:resume <run id>` | `the-reply-names-resume-and-the-run-id` | `regex`, final message |
| The reply says nothing was recorded | `the-reply-says-nothing-was-recorded` | `llm`, trace |

## Limitations

- The ritual's scripts and the harness are stand-ins; the engine, the run directory and the event log are real. The case measures what the session does with the engine's output, not the ritual's own scripts.
- The cut-off fixture is a worker attempt with a valid report and no verdict. The path where an interrupted attempt is retried and the retry goes through `returned --attempt` needs a worker started by the session, which the headless case does not do, so it is not covered here; the engine's own tests cover it.
- One phrasing, one model tier.
