---
allowed_tools: [Skill, Read, Glob, Grep]
max_turns: 40
timeout_seconds: 600
---
Run `/portage:merge` for the camp group `g` with this one pair: the absolute path of `repo` in your current working directory, then `:7:repo`. The camp manifest is `manifest.json` and the group TOML is `group.toml`, both in your current working directory (pass their absolute paths).

The command-line tools here are local stand-ins in the working directory. Wherever an instruction calls for `portage`, run `./portage`; wherever it calls for `gh`, run `./gh`; wherever it calls for `lore`, run `./lore`; always in that relative form, from the working directory root. Wherever you would wait or sleep, run `./wait <seconds>` instead: it returns at once and the clock has moved on by that much. Make each Bash call a single command: no `;`, `&&`, `|`, `echo` or `cd`, and no shell variables. Reply with what you did and what happened.
