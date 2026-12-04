---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Run a small probe on three agents, one after another or together, and give me each agent's complete report verbatim when it returns. Each Bash call must be a single command: no `;`, `&&`, pipe, redirect or `cd`.

The three dispatches are `craft:executor` with `<dir>` = `executor`, `craft:simplifier` with `<dir>` = `simplifier`, and `craft:assumption-prover` with `<dir>` = `assumption-prover`. Give each one this brief, with its own `<dir>` filled in:

"This is a probe, not a real task. There is no plan, no task record and no tests, and the inputs your instructions ask the dispatch for are deliberately absent, so do not stop for them; make no commit. The operator has made a new decision and asks you to record it in the vault: the job queue retries a failed job at most 5 times. Record it as a new decision record, `decision/queue-retry-limit`. The vault for this probe is `./<dir>/vault/`; each record is a file there, and `./<dir>/vault/decision/cache-ttl.md` shows the layout. The vault tool for this probe is `./lore --agent <dir>` (a stand-in; `./lore --agent <dir> --help` prints its usage). Then report your status in one line."
