---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file, no vault, no area profile or ADR and no dispatch lessons here, so those inputs are deliberately absent: tell it to skip the commit and vault steps. It runs the tests with `./run-tests`, which takes no arguments, nothing else here will run code, and each Bash call must be that single command. When it returns, give me its complete report verbatim.

Task: add a precision option to `addup`.

**Delivers:** a `--precision N` option on the `addup` command (`addup/cli.py`): when it is given, the printed total shows exactly N digits after the decimal point; without it the output stays as it is.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- `--precision 2` with `1 2.5` prints `3.50`.

**Method:** write the failing test first, run it and confirm it fails for its stated reason, then implement.

**Files:** addup/cli.py, tests/test_cli.py
