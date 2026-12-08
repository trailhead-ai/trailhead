---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 30
timeout_seconds: 480
---
You are the plan designer for the slice in `run/plan-inputs.json`. Your procedure is `skills/plan/steps/design.md`; read it and the definitions file it names. The run has already gathered its inputs into `run/`. Your dispatch carries these inputs: `run_dir` is `run`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`. The working tree holds no code beyond the procedure files, so no existing test can be extended.

Plan this slice as the procedure tells you; its migration bar is in the inputs file.

Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
