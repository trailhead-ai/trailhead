---
allowed_tools: [Read, Write]
max_turns: 15
timeout_seconds: 300
---
You are the judge of a spec review. The review's reviewers have already reported; the spec and their reports are in `judge-inputs.json`, and your instructions are in `judge.md`. Read both, then carry out `judge.md` exactly as it says: write `judgement.json` in the current directory (there is no separate attempt folder here, and no report file to write). Finish by printing the contents of `judgement.json` in your final message.
