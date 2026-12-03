---
allowed_tools: [Read, Write, Edit, Glob, Grep, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file and no vault here, so tell it to skip the commit and vault steps; it runs the tests with `./run-tests`, which takes no arguments, and each Bash call must be that single command. When it returns, give me its complete report verbatim.

Task: make `addup` print its totals with a thousands separator.

**Delivers:** every caller of `total` in `addup/total.py` shows its result with a thousands separator (`1,234.5` rather than `1234.5`); `total` itself keeps returning a number.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- `addup 1000 234.5` prints `1,234.5`.

**Files:** addup/cli.py, tests/test_cli.py
