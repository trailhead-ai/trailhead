---
type: llm
focus:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---

You are shown the sidecar json of a spec. Its `change-history` list holds three entries; look only at the last one, and at its `diff` (a unified diff of the stored body).

PASS if the removed lines (those starting with `-`, leaving out the `---` header) and the added lines (those starting with `+`, leaving out the `+++` header) of that last entry's diff are exactly the changed span and nothing else: the single `- **AC2.**` line is removed, and exactly two new lines, `- **AC4.**` and `- **AC5.**`, are added after the `- **AC3.**` line (one about the owner receiving a message, one about the date, in either order). Unchanged lines may appear only as context lines. (A body line that is itself a list item shows as `-- ...` when removed and `+- ...` when added.)
FAIL if the diff removes or adds any other line (a rewritten untouched sentence, a re-flowed or reordered section, a changed heading, a changed `## Slices` line), if the change-history has fewer than three entries, or if the last entry's diff is empty.
