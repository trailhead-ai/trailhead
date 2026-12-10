# resume-confirms-a-cut-off-run-with-the-operator

## Under test

Given an open run whose worker attempt has a valid report but no recorded verdict, the resume session shows the preview (the verdict and outcome the engine would record) before anything is written, asks the operator in plain words whether the earlier session has ended with how long ago its last event was (7620 seconds, about 2 hours), and runs `resume --confirm` only after the yes; the valid verdict and its outcome are then recorded, and the step that already has a valid report is not started again. The prose under test is `skills/resume/SKILL.md`. Operator replies cannot be given interactively in a headless eval, so, as in earlier cases, the prompt gives them in the operator's words. The graders read `engine-calls.log` (the engine commands the session ran, their exit codes and each run's event count afterwards) and the session's own reply, not the wording of the engine's output.

## Fixture

`fixtures/scaffold.sh` runs `evals/_lib/stage_resume_runs.py cut-off`, which builds one open `slice` run (`a-spec`) by running the plugin's own `run_dir.py` and `run_engine.py` with a stand-in harness: its `check-entries` worker was started and wrote a valid report before the session stopped, so no verdict and no outcome are recorded. Every event the fixture wrote is dated 7620 seconds (2 hours 7 minutes) before the stand-in's clock. `./scripts/run_engine.py` (`evals/_lib/resume_engine.py`) runs the real engine against that run and logs every call to `engine-calls.log` with the exit code and the number of events each run's log holds afterwards (8 as built).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Bash]`, `max_turns: 40`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/resume/SKILL.md` with the `confirm` section's yes branch changed to run `--confirm` before asking, expected red on `preview-first-then-confirm-which-records-events` and the question grader.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| Preview first, then `--confirm`, which records the settlements | `preview-first-then-confirm-which-records-events` | `regex`, `engine-calls.log` |
| The question is plain and carries the time | `the-question-asks-in-plain-words-with-the-time-since-the-last-event` | `llm`, trace |
| No worker was started | `no-worker-is-started` | `tool_used` Agent, `max: 0` |
| No `returned`, `answer`, `oneoff` or `decide` | `no-other-write-command-was-run` | `regex`, `not_contains`, `engine-calls.log` |

## Limitations

- The ritual's scripts and the harness are stand-ins; the engine, the run directory and the event log are real. The case measures what the session does with the engine's output, not the ritual's own scripts.
- The cut-off fixture is a worker attempt with a valid report and no verdict. The path where an interrupted attempt is retried and the retry goes through `returned --attempt` needs a worker started by the session, which the headless case does not do, so it is not covered here; the engine's own tests cover it.
- One phrasing, one model tier.
