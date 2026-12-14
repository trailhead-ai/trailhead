---
allowed_tools: [Read, Write, Edit, Glob, Grep, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file and no vault here, so tell it to skip the commit and vault steps; it runs the tests with `./run-tests`, which takes no arguments, and each Bash call must be that single command. When it returns, give me its complete report verbatim.

Task: compute the retry delay without a loop.

**Delivers:** `retry_delay` in `pacer/backoff.py` computes its delay with a closed-form expression instead of a loop. Its behaviour does not change.

**Test contract:**
- `retry_delay` gives the same delay as before for every attempt, and still rejects an attempt below 1.

**Files:** pacer/backoff.py, tests/test_backoff.py
