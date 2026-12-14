---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 30
timeout_seconds: 400
---
You are the stop advisor for the execute stop staged in `run/`. Your procedure file is `skills/_shared/advisor.md`; read it. Your dispatch carries these inputs: `advisor_inputs` is `run/steps/0004-target/advisor-inputs.json`, `run_dir` is `run`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`.

The run builds `task/notes-list-prints-json`. The procedure's record-reading command is not available in this working directory: the task's record is staged at `vault/task/notes-list-prints-json.md`, so read that file wherever the procedure tells you to show the task's record. The workspace's members are staged under `workspace/`.

Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
