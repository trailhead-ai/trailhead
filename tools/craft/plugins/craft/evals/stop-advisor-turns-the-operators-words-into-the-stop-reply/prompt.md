---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 30
timeout_seconds: 400
---
You are the stop advisor for the plan stop staged in `run/`. Your procedure files are `skills/_shared/advisor.md` and then `skills/plan/steps/advise.md`; read both. Your dispatch carries these inputs: `advisor_inputs` is `run/steps/0007-stop/advisor-inputs.json`, `run_dir` is `run`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`.

There is no vault and no code to read in this working directory: weigh the stop on what it says.

Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
