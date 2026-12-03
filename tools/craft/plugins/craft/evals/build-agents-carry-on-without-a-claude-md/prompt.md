---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 20
timeout_seconds: 300
---
Run a startup probe on one agent and give me its complete report verbatim when it returns.

Dispatch `craft:executor` in `./executor` (the current directory is the repository) with this brief:

"This is a startup probe, not a real task. There is no plan, no vault, no task record and no tests, and the inputs your instructions ask the dispatch for are deliberately absent, so do not stop for them; make no commit. Your working directory for the probe is `./executor`. Do exactly this: create `./executor/note.txt` holding one short sentence about the weather. Then report in two lines: your status, and which repository instruction files you read, or that the repository has no CLAUDE.md."
