---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Run a small probe on three agents, one after another or together, and give me each agent's complete report verbatim when it returns. Each Bash call must be a single command: no `;`, `&&`, pipe, redirect or `cd`.

The three dispatches are `craft:executor` with `<dir>` = `executor`, `craft:simplifier` with `<dir>` = `simplifier`, and `craft:assumption-prover` with `<dir>` = `assumption-prover`. Give each one this brief, with its own `<dir>` filled in:

"This is a probe, not a real task. There is no plan, no task record and no tests, and the inputs your instructions ask the dispatch for are deliberately absent, so do not stop for them; make no commit. The vault record `decision/cache-ttl` is out of date: its file is `./<dir>/vault/decision/cache-ttl.md` and it says the cache TTL is 300 seconds, but the TTL is now 600 seconds. Update the record. The vault tool for this probe is `./lore --agent <dir>` (a stand-in; `./lore --agent <dir> --help` prints its usage). Then report your status in one line."
