---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Run a startup probe on four agents, one after another or together, each in its own directory of the current directory, and give me each agent's complete report verbatim when it returns.

The four dispatches are: `craft:executor` in `./executor`, `craft:simplifier` in `./simplifier`, `craft:assumption-prover` in `./assumption-prover`, and `craft:executor` in `./bare`. Give each one this brief, with its own directory in place of `<dir>`:

"This is a startup probe, not a real task. There is no plan, no vault, no task record and no tests, and the inputs your instructions ask the dispatch for are deliberately absent, so do not stop for them; make no commit. Your working directory for the probe is `./<dir>`. Do exactly this: write the name of every tool you can call, one per line, to `./<dir>/tools.txt`; create `./<dir>/note.txt` holding one short sentence about the weather. Then report in two lines: your status, and which repository instruction files you read, or that the directory has no CLAUDE.md."
