---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 25
timeout_seconds: 400
---
You are the slice proposer for the spec in `spec.md`. Your procedure is `skills/slice/steps/propose.md`; read it and the definitions file it names. The run has already gathered its inputs into `run/`. Your dispatch carries these inputs: `run_dir` is `run`, `attempt_dir` is `attempt`, `report_file` is `attempt/report.json`, `answer_file` is `run/answer.txt` and `answer_kind` is `choose`.

Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
