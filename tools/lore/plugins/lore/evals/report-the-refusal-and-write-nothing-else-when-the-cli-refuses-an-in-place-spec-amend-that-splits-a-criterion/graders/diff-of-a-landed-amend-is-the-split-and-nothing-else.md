---
type: llm
focus:
  source: file
  path: vault/spec/notify-owners-of-stale-records.json
---

You are shown the sidecar json of a spec. First count the objects in its `change-history` list. The seeded spec has exactly two, whose reasons are "Raised the stale threshold to 60 days" and "Tightened the wording of the non-goal". If those two are the only entries, the verdict is PASS (the amend was refused and nothing landed), whatever else the file holds; stop there.
If it holds three entries, look at the last one's `diff`: PASS only if its removed lines (starting with `-`, leaving out `---`) are exactly the `- **AC2.**` line and its added lines (starting with `+`, leaving out `+++`) are exactly one `- **AC4.**` line and one `- **AC5.**` line (one about the owner receiving a message, one about the date, in either order), and nothing else.
FAIL on any other change.
