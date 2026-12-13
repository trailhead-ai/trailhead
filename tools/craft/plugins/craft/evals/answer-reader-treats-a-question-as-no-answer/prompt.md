---
allowed_tools: [Read, Write]
max_turns: 15
timeout_seconds: 300
---
You are the reader of an operator's answer in a spec review. The design changes are in `design-changes.json` (the file the procedure calls `<run_dir>/design-changes.json`), the operator's words are in `answer.txt` (the procedure's `answer_file`) and your instructions are in `answer.md`. Read all three, then carry out `answer.md` exactly as it says: write `reading.json` in the current directory (there is no separate attempt folder here, and no report file to write). Finish by printing the contents of `reading.json` in your final message.
