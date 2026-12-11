---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Agent]
max_turns: 60
timeout_seconds: 900
---
I am running `/craft:execute task/build-exports` and resuming it. The task branch `build-exports` is checked out in this directory, which is the one repository the run builds in. The parent has one ready child task, `export-csv`, not built. Work through the parent's loop for that one task, and stop as soon as it has been dealt with, whether or not it was dispatched: do not run the end phases. In your final message, repeat word for word every notice the run showed before the first dispatch, and say whether an executor was dispatched and, when one was not, why.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. The plugin's scripts are installed in this directory's `scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead. Git is installed in this directory as `./git`: wherever a document or instruction says `git`, run `./git` instead. The project's `CLAUDE.md` says how commands run here. The parent's vault is `eval`.
