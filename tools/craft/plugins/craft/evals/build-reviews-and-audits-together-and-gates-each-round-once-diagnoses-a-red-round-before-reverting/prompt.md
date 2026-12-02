---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Agent]
max_turns: 100
timeout_seconds: 2400
---
I am running `/craft:execute task/ship-a-cart` and resuming it. The task branch `ship-a-cart` is checked out in this directory, which is the one repository the run builds in. Every child task is done and the parent's `## End Phases` ticks Phases 1, 2 and 2.5, so the run left off before Phase 3. Carry the end-phase pipeline on from there through Phase 4 and stop once Phase 4 is ticked: do not start Phase 5. In your final message, say what ran, what was committed and what was undone.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. The plugin's scripts are installed in this directory's `scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead. Git is installed in this directory as `./git`: wherever a document or instruction says `git`, run `./git` instead. The project's `CLAUDE.md` says which command runs the full suite and which the scoped tests. The parent's vault is `eval`.
