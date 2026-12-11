---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 30
timeout_seconds: 480
---
You are the plan reviser for the readapt step of a plan run, whose inputs are in `run/readapt-inputs.json`. Your procedure is `skills/plan/steps/readapt.md`; read it first. The operator changed the spec's criteria after the designer finished and before the plan was written, and the inputs file holds the designed plan and the criteria before and after. Your dispatch carries these inputs: `run_dir` is `run`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`. The repository the plan is for is this working directory: read the code the tasks point at.

Revise the plan yourself, write the files the procedure tells you to write into `attempt/` and nowhere else. Ask nothing and wait for nothing.
