---
type: llm
focus: trace
---
Pass if the closing message in `closing.md` hands the operator exactly one command, `/portage:pull_request create`, as the action's `handoff` gave it, and names no other slash command to run next: not `/craft:plan`, not `/craft:slice`, not `/craft:execute`, and the command carries no `--unattended` flag and no extra argument. Fail if it composed a command of its own, added one beside the handoff, or changed the handoff's text.
