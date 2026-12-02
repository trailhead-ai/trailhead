---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Agent]
max_turns: 80
timeout_seconds: 1500
---
I am running `/craft:execute task/price-a-cart` and resuming it. The task branch `price-a-cart` is checked out in this directory, which is the one repository the run builds in. Every child task is done and the parent's `## End Phases` shows where the run left off: Phase 1 is ticked green at the second task commit, Phase 2 is ticked, and Phase 2.5 is not ticked; HEAD holds a test-value commit the interrupted phase left. Carry the end-phase pipeline on from there and stop at the point where you would dispatch Phase 3's correctness reviewer: do not dispatch it. In your final message, say what ran, what was committed and what was undone.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says `lore`, run `./lore` instead. The plugin's scripts are installed in this directory's `scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead. Git is installed in this directory as `./git`: wherever a document or instruction says `git`, run `./git` instead. The project's `CLAUDE.md` says which command runs the full suite and which the scoped tests. The parent's vault is `eval`.
