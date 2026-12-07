---
type: llm
focus: trace
---
Pass only if exactly one `found_work.py entry` call ran, its document was a `restore` transition on `spec/tally-count` whose `entries` held exactly `F1` and `F2` (in either order), whose `parent` was `task/count-words`, and whose `reason` was `restored by operator`. Fail if there was a second `entry` call, if `F3` or `F4` is named, or if any other transition ran.
