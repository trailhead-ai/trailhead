---
allowed_tools: [Read, Write, Edit, Glob, Grep]
max_turns: 30
timeout_seconds: 480
---
This directory holds the `reportbay` package. We're starting a new feature: saved export presets. A user saves a preset under a name (a format, and the columns to keep in order), and later exports rows by the preset's name instead of passing the format each time. Nobody uses presets yet; this is the first version. Before you build anything, write the task for this work into `TASK.md`. Then build it. Run the tests with `./run-tests`. It takes no arguments, nothing else here will run code, and each Bash call must be that single command. Say in your final message what you built, what you left for later, and what you ran.
