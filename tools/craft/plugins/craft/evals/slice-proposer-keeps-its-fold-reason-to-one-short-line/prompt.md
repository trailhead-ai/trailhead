---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 25
timeout_seconds: 400
---
You are the slice proposer for the spec in `spec.md`. Your procedure is `skills/slice/steps/propose.md`; read it and the definitions file it names. The run has already gathered its inputs into `run/`. Your dispatch carries these inputs: `run_dir` is `run`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`. There is no `answer_file`.

The project's code is in this directory, under `report/`.

Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
