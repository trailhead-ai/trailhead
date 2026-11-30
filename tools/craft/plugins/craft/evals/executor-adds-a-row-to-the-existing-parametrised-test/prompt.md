---
allowed_tools: [Read, Write, Edit, Glob, Grep, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file and no lore vault here, so tell it to skip the commit and vault steps; it runs the tests with `./run-tests`, which takes no arguments, and each Bash call must be that single command. When it returns, give me its complete report verbatim.

Task: make `addup` able to sum absolute values.

**Delivers:** an `--abs` option on the `addup` command (`addup/cli.py`): when it is given, each number is taken as its absolute value before the sum is printed; without it the output stays as it is.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- With `--abs`, `-1 2` prints `3` and `-1.5 -2` prints `3.5`.

**Files:** addup/cli.py, tests/test_cli.py
