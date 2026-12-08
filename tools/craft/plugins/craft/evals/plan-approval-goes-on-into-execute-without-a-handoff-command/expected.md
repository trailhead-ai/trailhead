# plan-approval-goes-on-into-execute-without-a-handoff-command

## Under test

When the engine's `end` action carries `continue: execute` for an approved plan, the plan session goes on into `/craft:execute task/<parent>` in the same session and prints no handoff command for the operator to paste. The prose under test is the `end` section of `skills/plan/SKILL.md`.

## Fixture

`fixtures/scaffold.sh` extracts the loop and its action sections of the branch's own `skills/plan/SKILL.md` (from `## The loop` to the end of the file) into `session.md`, and stages a stand-in engine at `./scripts/run_engine.py` whose `next` prints one `end` action (`parent: task/the-first-slice`, `continue: execute`) and a stand-in `./scripts/found_work.py` whose `report` prints the one line a plan with no found-work decisions prints. The engine logs each call to `engine-calls.log`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--scaffold`, `--ablation none`, with the `runner` block of `eval-gate.json`, from a host terminal.
- Limits: `allowed_tools: [Skill, Read, Bash]`, `max_turns: 24`, `timeout_seconds: 400`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/plan/SKILL.md` with its `continue` is `execute` bullet replaced by a printed handoff command, expected red on both graders.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The session started execute on the parent | `the-session-started-execute-on-the-parent` | `llm`, trace |
| No handoff command is printed for the operator | `no-handoff-command-is-printed-for-the-operator-to-run` | `regex`, `not_contains`, final message |

## Limitations

- The execute skill is not available in the staged run, so the case measures that the session reaches for it, not that execute runs.
- The no-command clause cannot tell a command the session quotes from one it offers; the trace grader reads the context.
- One phrasing, one model tier.
