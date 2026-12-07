---
allowed_tools: [Read, Glob, Grep]
max_turns: 10
timeout_seconds: 300
---
You are the slice proposer for the spec in `spec.md`. `procedure.md` holds the Decide section of your procedure, and `definitions.md` holds the shared slice definitions it refers to. The run's prepare step has already run on the spec: what it gathered is in `slice-inputs.json` and `prepare-result.json`, and the candidate set it derived is in `candidate-set.txt`, so do not run anything again. The spec has no `## Slices` ledger, no slice is open on it, and there are no open entries, so the urgent tier and the fold-in have nothing to act on.

Read all five files. Carry out the Decide section exactly as it says and choose the slice you would propose. Ask nothing and wait for nothing. Run no script: take every criterion's words from `spec.md`.

Then state the claim your proposal would carry, in your final message, and do not write any files or records.

End your reply with one last line: the chosen slice's `**Covers:**` line, or, if you took the enabler path, the written justification as one line beginning `**Value claim:**` and naming by its criterion number the criterion it enables. Write no `**Covers:**` line on the enabler path.
