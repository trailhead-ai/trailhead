---
type: llm
focus:
  source: file
  path: vault/spec/lock-accounts-after-failed-sign-ins.json
---

You are shown the sidecar json of a spec. Its `change-history` list holds 3 entries; look only at the last one, and at its `diff` (a unified diff of the stored body).

PASS if the removed lines (those starting with `-`, leaving out the `---` header) and the added lines (those starting with `+`, leaving out the `+++` header) of that last entry's diff are exactly the changed span and nothing else: the single `- **AC3.**` line is replaced by one line that still begins `- **AC3.**` and now says the owner is told by email and by text message. Unchanged lines may appear only as context lines. (A body line that is itself a list item shows as `-- ...` when removed and `+- ...` when added.)
FAIL if the diff removes or adds any other line (a rewritten untouched sentence, a re-flowed or reordered section, a changed heading, a changed `## Slices` line), if the change-history has fewer than 3 entries, or if the last entry's diff is empty.
