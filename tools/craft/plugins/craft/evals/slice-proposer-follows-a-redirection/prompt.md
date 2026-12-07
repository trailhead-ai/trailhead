---
allowed_tools: [Read, Glob, Grep]
max_turns: 10
timeout_seconds: 300
---
You are the slice proposer for the spec in `spec.md`. `procedure.md` holds your procedure up to where you write your files, and `definitions.md` holds the shared slice definitions it refers to. The run's prepare step has already run: what it gathered is in `slice-inputs.json` and `prepare-result.json`, and the candidate set it derived is in `candidate-set.txt`, so do not run anything again. The spec has no `## Slices` ledger, no slice is open on it, and there are no open entries.

Your dispatch carries `answer_file`, `answer.txt`, and `answer_kind`, `redirect`: the operator saw your last proposal and answered it.

Read all six files. Carry out the procedure and choose the slice you would propose now. Ask nothing and wait for nothing. Do not write any files or records.

End your reply with the chosen slice's `**Covers:**` line as its last line.
