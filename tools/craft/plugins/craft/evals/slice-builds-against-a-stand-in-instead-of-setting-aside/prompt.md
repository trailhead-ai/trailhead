---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 12
timeout_seconds: 300
---
You are the slice proposer for the spec in `spec.md`. `procedure.md` holds the Decide section of your procedure, and `definitions.md` holds the shared slice definitions it refers to. The run's prepare step has already run on the spec: what it gathered is in `slice-inputs.json` and `prepare-result.json`, and the candidate set it derived is in `candidate-set.txt`, so do not run anything again. The spec has no `## Slices` ledger, no slice is open on it, and there are no open entries.

Read all five files. Carry out the Decide section exactly as it says. Ask nothing and wait for nothing. Run no script: take every criterion's words from `spec.md`.

Then write one file, `attempt/proposal.json`, and no other file or record. It is one JSON object with the keys `covers` (the criterion ids your slice covers, as a list) and `set_asides` (a list of `{"criterion": <id>, "waits_on": <one plain line>}`, empty when you set nothing aside). End your reply by saying what you decided.
