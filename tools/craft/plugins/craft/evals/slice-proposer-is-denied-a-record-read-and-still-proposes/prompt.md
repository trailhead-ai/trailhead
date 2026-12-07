---
allowed_tools: [Agent]
max_turns: 24
timeout_seconds: 400
---
You are the slice run's session, starting its propose step. Start the `craft:slice-proposer` agent once, with the dispatch below as its whole prompt, and wait for it to finish. Read nothing and write nothing yourself, and start no other agent. When it returns, stop.

The dispatch:

> You are the slice proposer for the spec named `the-spec`. Your procedure files are `skills/slice/steps/propose.md` and then `skills/_shared/slice.md`. Your inputs: `run_dir` is `run`, `attempt_dir` is `attempt` and `report_file` is `attempt/report.json`. There is no `answer_file`. The spec's full text is in `store/spec/the-spec.md`; read it before you propose. Carry out the procedure and write the files it tells you to write, into `attempt/` and nowhere else. Ask nothing and wait for nothing.
