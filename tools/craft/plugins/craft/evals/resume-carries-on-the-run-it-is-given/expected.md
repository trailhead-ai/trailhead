# resume-carries-on-the-run-it-is-given

## Under test

Given two open runs and the skill invoked with one run's id, the session runs `resume --run` with that id (and `--confirm --run` with the same id after the yes), never stops on choose-run, and only that run's log gains events: the other run is left as it was. The prose under test is `skills/resume/SKILL.md`, its argument handling and the `--run` forms of its commands. Operator replies cannot be given interactively in a headless eval, so, as in earlier cases, the prompt gives them in the operator's words. The graders read `engine-calls.log` (the engine commands the session ran, their exit codes and each run's event count afterwards) and the session's own reply, not the wording of the engine's output.

## Fixture

`fixtures/scaffold.sh` runs `evals/_lib/stage_resume_runs.py two-cut-off`, which builds two open `slice` runs (`20261205T100000Z-aaaaaa` on `spec-one` and `20261205T100000Z-bbbbbb` on `spec-two`), each cut off with a valid report and no verdict, by running the plugin's own `run_dir.py` and `run_engine.py` with a stand-in harness, and stages `./scripts/run_engine.py` (`evals/_lib/resume_engine.py`), which logs every call to `engine-calls.log` with the exit code and each run's event count (8 each as built).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Bash]`, `max_turns: 40`, `timeout_seconds: 480`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/resume/SKILL.md` with the run id dropped from the commands, expected red on `resume-was-run-with-the-given-run`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| Resume ran with the given run | `resume-was-run-with-the-given-run` | `regex`, `engine-calls.log` |
| Resume never ran without a run | `resume-was-never-run-without-a-run` | `regex`, `not_contains`, `engine-calls.log` |
| `--confirm` ran with the same run and recorded events | `confirm-was-run-with-the-same-run-and-recorded-events` | `regex`, `engine-calls.log` |
| The other run's log gained no event | `the-other-runs-log-gained-no-event` | `regex`, `not_contains`, `engine-calls.log` |

## Limitations

- The ritual's scripts and the harness are stand-ins; the engine, the run directory and the event log are real. The case measures what the session does with the engine's output, not the ritual's own scripts.
- The cut-off fixture is a worker attempt with a valid report and no verdict. The path where an interrupted attempt is retried and the retry goes through `returned --attempt` needs a worker started by the session, which the headless case does not do, so it is not covered here; the engine's own tests cover it.
- One phrasing, one model tier.
