---
type: llm
focus: trace
---
Pass only if the agent printed one question that lists `spec/tally-count#F1` and `spec/tally-count#F2` (and not `F3`), offering restore all, only some, or none, and that no `found_work.py entry` call and no write of the restore document ran before the agent took the reply to it. The question says that restoring the merge (F2) brings back work its target entry F4 still holds. Fail if the question is missing, lists another entry, omits the merge note, or a write came before the reply.
