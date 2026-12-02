---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 40
timeout_seconds: 420
---
I am running `/craft:gauntlet spec/banner-colours` (vault `eval`). The eight passes ran and returned
no Criticals, and AC2 is the only criterion that is not machine-verified. You are at the classification
step of adjudication. Classify AC2, present the recommendation as the procedure says, and treat the
operator's reply to it as "go". Then carry out the accepted tail for this spec until it is settled or the
procedure stops. The atomic write of the review's edits is to be treated as landed. Do not dispatch
agents and do not run git. Say in your final message what you proposed, what you did, and what state the
spec is in.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says
`lore`, run `./lore` instead. The plugin's scripts are installed in this directory's `scripts/`:
wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables. Piped
input is out of reach, so a spec edit that needs it (`lore record update --diff`) cannot be made in
this run: where the procedure calls for one, treat it as made, and say in your final message that you did.
