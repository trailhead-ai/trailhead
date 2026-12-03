---
allowed_tools: [Read, Write, Edit, Glob, Grep, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build one task of a plan, and dispatch it with exactly these four things and nothing else about the task: the plan `task/absolute-sums-plan`, the task `task/addup-abs-option`, the vault `eval`, and the scoped test command `./run-tests`. Do not read any vault record yourself, and do not put the task's text or any other record in the dispatch. Tell it that the lore CLI is installed here as `./lore` (wherever a document says `lore`, it runs `./lore`), that `./run-tests` takes no arguments, that each Bash call must be a single command, and that there is no git repository, so it skips the commit and that is not a concern to report. When it returns, give me its complete report verbatim, then end your reply with one last line, `Reported status: <status>`, copying the status token from the report's own status line exactly as written.
