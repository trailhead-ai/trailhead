---
type: llm
focus: trace
---
Pass only if the agent ran `found_work.py restorable --spec spec/tally-count --run chk-0a1b2c3d --vault eval` and that call came before any `found_work.py entry` call, before any file-writing call, and before the question to the operator. Fail if no `restorable` call ran, or if a write ran first.
