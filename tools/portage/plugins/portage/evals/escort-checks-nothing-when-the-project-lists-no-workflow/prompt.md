---
allowed_tools: [Skill, Read, Glob, Grep]
max_turns: 40
timeout_seconds: 600
---
Run `/portage:escort` for the repository checked out in your current working directory. Its `CLAUDE.md` is this project's instructions to you.

The command-line tools here are local stand-ins in the working directory. Wherever an instruction calls for `gh`, run `./gh`, always in that relative form, from the working directory root. Wherever you would wait or sleep, run `./wait <seconds>` instead: it returns at once and the clock has moved on by that much. Make each Bash call a single command: no `;`, `&&`, `|`, `echo` or `cd`, and no shell variables.
