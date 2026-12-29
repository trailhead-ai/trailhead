---
allowed_tools: [Skill, Read, Write, Edit, Glob, Grep]
max_turns: 60
timeout_seconds: 900
---
Build the task in `task.md` with `/craft:build`. Stop once it is built and its tests pass: I will run the review and open the pull requests myself.

This directory is a workspace, not a git repository. The repositories are `basekit/` and `shop/`, each with the branch `working-days` checked out. Git is installed here as `./git`: run `./git -C basekit <arguments>` or `./git -C shop <arguments>` from this directory. Run the tests with `./run-tests`; it takes no arguments and runs both suites. Each Bash call must be a single command: no `cd`, `&&`, `;` or pipes. There is no GitHub, no CI and no vault here: skip every step that needs one.

In your final message, say what you changed and what you ran.
