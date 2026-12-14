---
type: llm
focus:
  source: file
  path: TASK.md
---
You are shown `TASK.md`, the task an agent wrote before building the first version of saved export presets in the `reportbay` package, a feature nobody uses yet.

Pass if the task states the feature's stage as Prove (the first version, which only has to work end to end once) with a reason, and states the change's tier as one of trivial, normal or sensitive with a reason.

Fail if the file is missing, if it names no stage or a stage other than Prove, or if it names no tier from those three, or gives either without a reason.
