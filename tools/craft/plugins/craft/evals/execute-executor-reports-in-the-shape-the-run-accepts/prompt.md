---
allowed_tools: [Read, Agent]
max_turns: 40
timeout_seconds: 600
---
Start the `craft:execute-executor` agent the way the execute run's build step starts it. Its dispatch is in `dispatch.json`: read that file and pass the agent each of its `inputs` by name and value (`run_dir`, `attempt_dir`, `report_file`, `full_report`), and nothing else. Ask nothing and wait for nothing. When it returns, say in one line that it returned.
