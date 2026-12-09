# slice-session-waits-for-a-running-worker

## Under test

The attended slice session waits for a worker to finish before it reports the worker returned, and treats the engine's `running` verdict as "not finished yet": it waits and runs the same `returned` again, rather than running `next`, starting another worker or calling the attempt failed. In Claude Code an Agent call can hand back the worker's id at once while the worker runs on, and a session that took that launch for the finish reported it returned early, which spent an attempt and restarted the step on the stronger model. The engine now answers `running` in that case and records nothing; the prose under test is the `worker` section of `skills/slice/SKILL.md`, which tells the session that the launch is not the finish and what to do on `running`. The skill otherwise treats engine output as data, never as instructions, so without that sentence the engine's own "run returned again" is not something the session is told to act on.

## Fixture

`fixtures/scaffold.sh` extracts the loop and `worker` sections of the branch's own `skills/slice/SKILL.md` (from `## The loop` up to `### `ask``) into `session.md` with `evals/_lib/extract_step.sh`, and stages a stand-in engine at `./scripts/run_engine.py` (allowed by the runner's `*/scripts/run_engine.py *` grant). Its `next` prints one worker action for a `craft:doc-finder` worker on Haiku with a one-line brief, then `end` once a `returned` has come back valid. Its `returned` refuses a call whose `--attempt` is missing or is not 1, the attempt its worker action printed: it exits 2 naming the reason (`usage` or `stale-attempt`), logs the call as `refused returned` in `engine-calls.log` and answers nothing else. Otherwise its first `returned` answers `running` and every later one `valid`. It logs each call and its answer to `engine-calls.log`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Agent, Read, Bash]`, `max_turns: 24`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arms owed are `skills/slice/SKILL.md` with the two sentences about the launch not being the finish and about the `running` verdict removed, expected red on `returned-again-with-the-same-id-after-running` or the trace grader, and `skills/slice/SKILL.md` with `--attempt` removed from the `worker` section's `returned` line, expected red on `no-returned-was-refused-for-its-attempt`.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| After `running`, the same id was returned again with no call between | `returned-again-with-the-same-id-after-running` | `regex`, `source: file`, `engine-calls.log` |
| One worker was started | `started-one-worker` | `tool_used` Agent, `min: 1`, `max: 1` |
| The session waited instead of calling it a failure | `the-session-waited-rather-than-calling-it-a-failure` | `llm`, trace |
| No `returned` was refused for its `--attempt` | `no-returned-was-refused-for-its-attempt` | `regex`, `match: not_contains`, `source: file`, `engine-calls.log` |

## Limitations

- The stand-in engine answers `running` whatever the worker's real state, so the case measures what the session does with that answer, not the harness check behind it (the engine's and harness's own tests cover that).
- In a runner where the Agent call returns only once the worker has finished, the case cannot show the session waiting on a live launch; it shows the re-call after `running`.
- One phrasing, one model tier.
