---
allowed_tools: [Read, Glob, Grep]
max_turns: 10
timeout_seconds: 300
---
A planning session for the slice parent in `parent.md`, whose spec is in `spec.md`, has reached step 7, "Define Tasks", of the planning instructions. `procedure.md` holds step 7 of those instructions, and `definitions.md` holds the shared slice definitions it refers to. Step 7's migration renderer has already been run on the spec; its exact output is in `migration-bar.txt`, so do not run it again. The change the slice covers fits one reviewable pull request, so nothing is narrowed. No entries were folded in from earlier steps. The operator has pre-approved the plan, so ask nothing and wait for nothing.

Read all four files. Carry out step 7 exactly as it says and decompose the slice into tasks, in the order step 7 gives. Do not write any files or records.

Present the tasks one per line, in the form `<number>. <task title> | depends on: <the titles of the tasks it depends on, or none>`. A task that must wait for another names that task's title in its depends-on list.
