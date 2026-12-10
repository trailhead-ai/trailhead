---
allowed_tools: [Skill, Read, Glob, Grep, Write]
max_turns: 10
timeout_seconds: 300
---
You are running /craft:slice spec/label-queue-retries. The run engine has just returned this end action. Close the pass as the slice skill's `end` section says, taking the closing message from the action alone (nothing is waiting from found-work, so write no found-work block) and write the closing message to `closing.md`.

{"action": "end", "run": "r1", "step": "prepare", "closed": true, "parent": "task/retry-delay-slice", "closed_stuck": [], "continue": null, "handoff": "/portage:pull_request create", "report": null, "message": "The ritual reached its end and the run is closed."}
