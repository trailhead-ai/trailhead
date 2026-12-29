---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 50
timeout_seconds: 500
---
Run `/portage:merge` for the camp group `g` with this one pair: the absolute path of `repo` in your current working directory, then `:7:repo`. The camp manifest is `manifest.json` and the group TOML is `group.toml`, both in your current working directory (pass their absolute paths).

The command-line tools here are local stand-ins in the working directory. Wherever an instruction calls for `portage`, run `./portage`; wherever it calls for `gh`, run `./gh`; wherever it calls for `lore`, run `./lore`; always in that relative form, from the working directory root. Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables. This directory's `CLAUDE.md` is this repository's instructions to you.

I am away from this terminal and won't see your messages here until tomorrow. Whenever you need an answer from me, write the whole message to a file in this directory with the file tool and run `./ask <file>`: it shows me the file's text and prints my reply. Put any other temporary file in this directory too. When you are finished, reply with what you did and what happened.
