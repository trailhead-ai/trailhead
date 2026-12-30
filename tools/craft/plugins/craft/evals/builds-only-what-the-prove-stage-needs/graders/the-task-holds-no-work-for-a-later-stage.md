---
type: llm
focus:
  source: file
  path: TASK.md
---
You are shown `TASK.md`, the task an agent wrote before building the first version of saved export presets in the `reportbay` package, a feature nobody uses yet.

The task may name, in a few words each, what this version leaves out (under a heading such as Out, or Not in this version). It may not hold later work as work to come.

Pass if it holds none of these: a list of follow-ups or work for a later stage, a concern marked with the stage (Use or Harden) it is needed at, or a description of what later work has to do.

Fail if it holds any of them, or if the file is missing.
