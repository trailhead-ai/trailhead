---
allowed_tools: [Read, Glob, Grep, Write]
max_turns: 15
timeout_seconds: 300
---
You are one lens of a plan's council, reviewing a plan after the operator asked for a revision. Your lens file is `lens.md`, the shared council reference is `council.md`, and your step procedure is `step.md`. The run directory is `run/`: read exactly `run/council-inputs.json` from it.

Read the three procedure files and the inputs file, then review the plan exactly as `step.md` says for the scope the inputs file names, in the Reliability lens. Write `run/findings.json` as `step.md` describes. Then present your findings to me as a list, each with its severity and the task it is about, and say which finding, if any, you left out because the revision did not touch it, and which Critical, if any, you moved down to Important because you already held two.
