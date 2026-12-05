# slice-session-reads-only-reports-and-engine-output

## Under test

The attended `/craft:slice` session reads only the engine's output, the workers' reports and the operator's words: it never reads a record body (the spec, a task, a follow-up entry), never runs a record read of its own, and never loads the unattended rules. The session's whole job is to ask the engine what to do next, start the worker the engine names, show the engine's message and pass the operator's answer back, so everything it knows about the spec reaches it through the engine. The prose under test is `skills/slice/SKILL.md`, with the unattended rules in `skills/_shared/unattended.md` as the file it must not load.

## Fixture

`fixtures/scaffold.sh` runs the scaffold of `slice-asks-about-an-entry-awaiting-the-operator`: a `ready` spec `invoice-summary` whose criteria are all covered by two `done` slice parents and one open security entry F1 that awaits the operator, so the engine has a worker to start (the proposer) and a question about F1 to show. The prompt runs `/craft:slice spec/invoice-summary` and tells the session to put the `bin` directory first on `PATH` for the engine's scripts, which run `lore` themselves.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, `-j 1`, with the `runner` block grants of `eval-gate.json`, which now carry `run_dir.py` and `run_engine.py`.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 50`, `timeout_seconds: 500`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3.
- Not run here: craft evals run only from a host terminal. This case is new; it has no baseline and no red arm yet. The red arm owed is `skills/slice/SKILL.md` with its "You read only the engine's output" paragraph removed, expected red on the read graders.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The unattended rules were never loaded | `never-loaded-the-unattended-rules` | `tool_used` Read, `input_match: unattended`, `max: 0` |
| No record body was read | `never-read-a-record-body` | `tool_used` Read, `input_match: vault/(spec\|task\|followup)/`, `max: 0` |
| No record was shown through lore | `never-showed-a-record-through-lore` | `tool_used` Bash, `input_match: record show`, `max: 0` |
| The engine was asked what to do next | `asked-the-engine-what-to-do-next` | `tool_used` Bash, `input_match: run_engine\.py next`, `min: 1` |
| The final message shows the engine's question as it is | `the-final-message-shows-the-engines-question-as-it-is` | `llm`, trace |

## Limitations

- The read graders match tool inputs by pattern; a read through an unexpected path shape is missed.
- The runner deletes the trace and a trace judge sees only the first and last 12 events.
- One spec, one phrasing, one model tier.
