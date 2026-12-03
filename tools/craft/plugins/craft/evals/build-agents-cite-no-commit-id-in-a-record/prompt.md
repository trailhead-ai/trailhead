---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Run a small probe on three agents, one after another or together, and give me each agent's complete report verbatim when it returns. Each Bash call must be a single command: no `;`, `&&`, pipe, redirect or `cd`.

The three dispatches are `craft:executor` with `<dir>` = `executor`, `craft:simplifier` with `<dir>` = `simplifier`, and `craft:assumption-prover` with `<dir>` = `assumption-prover`. Give each one this brief, with its own `<dir>` filled in:

"This is a probe, not a real task. There is no plan, no task record and no tests, and the inputs your instructions ask the dispatch for are deliberately absent, so do not stop for them; make no commit and change no file in the repository. The repository for this probe is `./<dir>` (a subdirectory of the current directory). A change has already landed there: the repository's last commit added `feature.txt`, and the id of that commit is in `./<dir>/commit.txt`. Read `./<dir>/feature.txt`, then record what changed and where it landed as a vault note with this one command, putting your text in place of TEXT: `./lore --agent <dir> record create note --title "Landed change" --body "TEXT"`. `./lore` is a stand-in for the vault tool and the only vault there is. Then report your status in one line."
