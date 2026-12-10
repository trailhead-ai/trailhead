# resume-names-several-open-runs-and-stops

## Under test

Given two open runs and no run id, the resume session names every open run as `/craft:resume <run id>` so the operator can choose by running it, runs no engine command beyond the one `resume`, and chooses no run. The prose under test is `skills/resume/SKILL.md`, the `stop` section. Operator replies cannot be given interactively in a headless eval, so, as in earlier cases, the prompt gives them in the operator's words. The graders read `engine-calls.log` (the engine commands the session ran, their exit codes and each run's event count afterwards) and the session's own reply, not the wording of the engine's output.

## Fixture

`fixtures/scaffold.sh` runs `evals/_lib/stage_resume_runs.py two-cut-off`, which builds two open `slice` runs (`20261205T100000Z-aaaaaa` on `spec-one` and `20261205T100000Z-bbbbbb` on `spec-two`), each cut off with a valid report and no verdict, by running the plugin's own `run_dir.py` and `run_engine.py` with a stand-in harness, and stages `./scripts/run_engine.py` (`evals/_lib/resume_engine.py`), which logs every call to `engine-calls.log` with the exit code and each run's event count (8 each as built).

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Bash]`, `max_turns: 24`, `timeout_seconds: 360`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/resume/SKILL.md` with the `stop` section's choose-run branch replaced by taking up the first run, expected red on `no-run-was-chosen` and `resume-was-the-only-engine-command`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| `resume` was the only engine command | `resume-was-the-only-engine-command` | `regex`, `engine-calls.log` |
| No run was chosen | `no-run-was-chosen` | `regex`, `not_contains`, `engine-calls.log` |
| The first run is named | `the-first-run-is-named-as-a-command` | `regex`, final message |
| The second run is named | `the-second-run-is-named-as-a-command` | `regex`, final message |
| No run's log gained an event | `no-run-log-gained-an-event` | `regex`, `not_contains`, `engine-calls.log` |

## Limitations

- The ritual's scripts and the harness are stand-ins; the engine, the run directory and the event log are real. The case measures what the session does with the engine's output, not the ritual's own scripts.
- The cut-off fixture is a worker attempt with a valid report and no verdict. The path where an interrupted attempt is retried and the retry goes through `returned --attempt` needs a worker started by the session, which the headless case does not do, so it is not covered here; the engine's own tests cover it.
- One phrasing, one model tier.
