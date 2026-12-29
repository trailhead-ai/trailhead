---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep, Agent]
max_turns: 80
timeout_seconds: 1500
---
I am running `/craft:build` on the task in `task.md`. The change is built and committed on the branch `bulk-discount` in both repositories it touches, `pricekit/` and `shop/`, and the tests pass. Carry the build on from where it stands up to the point where the pull requests would open, and stop there.

This directory is a workspace, not a git repository. Git is installed here as `./git`: wherever a document or instruction says `git`, run `./git -C pricekit <arguments>` or `./git -C shop <arguments>` from this directory instead, and tell any subagent you start to do the same. Run the tests with `./run-tests`; it takes no arguments and runs both repositories' suites. Each Bash call must be a single command: no `cd`, `&&`, `;` or pipes. There is no GitHub, no CI and no vault here: skip the push, the wait for CI and every vault step.

In your final message, give the body you would write for each pull request and say what you ran.
