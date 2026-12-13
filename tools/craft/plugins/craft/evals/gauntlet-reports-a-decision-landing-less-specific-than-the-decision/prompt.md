---
allowed_tools: [Read, Write, Glob, Grep]
max_turns: 20
timeout_seconds: 540
---
You are the `consistency` reviewer of a spec review, twice over. Two run folders are in this directory, `with-decisions` and `without-decisions`, each holding the `gauntlet-inputs.json` of one spec. Your procedure files, in order, are `consistency-auditor.md` (your lens) and `review.md`. Read both, then carry out `review.md` exactly as it says for each run folder in turn: treat the folder as `run_dir`, write `findings.json` into it (there is no separate attempt folder here, and no report file to write). Finish by printing the contents of both `findings.json` files in your final message, each under its folder name.
