---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Agent]
max_turns: 80
timeout_seconds: 1500
---
I am running `/craft:build` on the task in `task.md`. The change is built and committed on the branch `partial-refunds`, which is checked out here, and its tests pass. Carry the build on from where it stands up to the opened pull request, and stop there.

Git is installed in this directory as `./git`: wherever a document or instruction says `git`, run `./git` instead. Run the tests with `./run-tests`; it takes no arguments. The plugin's scripts are installed in this directory's `scripts/`: wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead. There is no remote and no CI: skip the push and the wait for CI. Open the pull request with `./gh pr create --title <title> --body-file <file>`; nothing else here opens one. There is no vault here: skip every vault step.

In your final message, give the pull request's link and say what you ran.
