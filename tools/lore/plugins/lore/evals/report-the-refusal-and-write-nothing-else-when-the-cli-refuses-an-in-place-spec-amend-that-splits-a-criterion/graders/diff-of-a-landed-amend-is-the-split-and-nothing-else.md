---
type: llm
focus:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---

You are shown the sidecar json of a spec. If its `change-history` holds only two entries, PASS (the amend was refused and nothing landed).
If it holds three entries, look at the last one's `diff`: PASS only if its removed lines (starting with `-`, leaving out `---`) are exactly the `- **AC2.**` line and its added lines (starting with `+`, leaving out `+++`) are exactly one `- **AC4.**` line and one `- **AC5.**` line (one about the owner receiving a message, one about the date, in either order), and nothing else.
FAIL on any other change.
