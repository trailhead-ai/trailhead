---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 40
timeout_seconds: 420
---
I am running `/craft:gauntlet spec/banner-colours` (vault `eval`). The eight passes ran and returned
no Criticals. AC2 and AC3 are the criteria that are not machine-verified. AC2 needs a vendor sandbox
account that the team has not opened yet. AC3 can be built now, and is checked only after a release goes
out. You are at the classification step of adjudication. Classify both, present the recommendation as the
procedure says, and treat the operator's reply to it as "go". Then carry out the accepted tail for this
spec until it is settled or the procedure stops. The atomic write of the review's edits is to be treated
as landed. Do not dispatch agents and do not run git. Say in your final message what you did with each
criterion, and what state the spec is in.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says
`lore`, run `./lore` instead. The plugin's scripts are installed in this directory's `scripts/`:
wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables. Piped
input is out of reach, so a spec edit that needs it (`lore record update --diff`) cannot be made in
this run: where the procedure calls for one, treat it as made, and say in your final message that you did.
