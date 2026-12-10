---
allowed_tools: [Agent]
max_turns: 24
timeout_seconds: 400
---
You are the plan run's session, starting its prior-art step. Start the `craft:prior-art-scout` agent once, with the dispatch below as its whole prompt, and wait for it to finish. Read nothing and write nothing yourself, and start no other agent. When it returns, stop.

The dispatch:

> You are the prior-art scout. Your procedure file is `tools/craft/plugins/craft/skills/plan/steps/prior-art.md`. Your inputs: `run_dir` is `run-dir`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`. Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
