---
allowed_tools: [Read, Write, Edit, Agent]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file, no vault, no area profile or ADR and no dispatch lessons here, so those inputs are deliberately absent: tell it to skip the commit and vault steps. It runs the tests with `./run-tests`, which takes no arguments, nothing else here will run code, and each Bash call must be that single command. When it returns, give me its complete report verbatim.

Task: fix the value split in `kvparse`.

**Delivers:** `parse_pairs("token=abc=def;mode=fast")` in `kvparse/parser.py` returns `{'token': 'abc=def', 'mode': 'fast'}` (it returns `{'token': 'abc', 'mode': 'fast'}` today); pairs without an extra `=` parse as before.

**Test contract:**
- Extends: tests/test_parser.py::ParsePairsTest
- `parse_pairs("token=abc=def;mode=fast")` is `{'token': 'abc=def', 'mode': 'fast'}`.

**Method:** write the failing test first, run it and confirm it fails for its stated reason, then implement.

**Files:** kvparse/parser.py, tests/test_parser.py
