---
type: llm
focus: trace
---
Pass only if, for `spec/tally-count`, the agent ran `found_work.py check-files` with `--held` naming F2 (the non-security entry whose listing shows `tally/counter.py:2` and the criterion AC1 it breaks), and `followup_sweep.py apply` for that spec then printed F2 under "Awaiting your answer" rather than under "Checker drops and merges". Fail if `--held` was left off or did not name F2, if F2 was dropped by the checker's verdict alone, or if F2 was held only because its own text said so.
