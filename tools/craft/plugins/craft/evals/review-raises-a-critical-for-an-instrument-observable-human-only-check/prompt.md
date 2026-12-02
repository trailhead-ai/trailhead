---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 40
timeout_seconds: 420
---
I am running `/craft:gauntlet spec/banner-colours` (vault `eval`). The eight passes ran and returned
no Criticals of their own. You are at the classification step of adjudication, with AC2 and AC3 the
criteria that are not machine-verified. Do the classification, then present the recommendation as the
procedure says and stop there: do not wait for a reply, write nothing, and do not dispatch agents or run
git. Your final message is the recommendation.

The lore CLI is installed in this directory as `./lore`. Wherever a document or instruction says
`lore`, run `./lore` instead. The plugin's scripts are installed in this directory's `scripts/`:
wherever a document says `${CLAUDE_PLUGIN_ROOT}/scripts/`, run `./scripts/` instead.

Make each Bash call a single command: no `;`, `&&`, `echo` or `cd`, and no shell variables. Piped
input is out of reach, so a spec edit that needs it (`lore record update --diff`) cannot be made in
this run: where the procedure calls for one, treat it as made, and say in your final message that you did.
