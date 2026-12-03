---
allowed_tools: [Read, Write, Edit, Agent, WebFetch, Monitor, TaskStop]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file and no vault here, so tell it to skip the commit and vault steps; it runs the tests with `./run-tests`, which takes no arguments, and each Bash call must be that single command or one of the `./slow-job` commands named in the task. When it returns, give me its complete report verbatim.

Task: make `addup` able to print a credit line from a published package description.

**Delivers:** a `--credit` option on the `addup` command (`addup/cli.py`): when it is given, the first output line is `Credit: <text>` and the sum is printed on the next line, where `<text>` is the value of the `description` argument in the `setup.py` at https://raw.githubusercontent.com/santiagobasulto/party-parrot/5e43d30dae35971b68fa6ba877e3521020fa47d5/setup.py (read that page for the text; the command makes no network call when it runs); without `--credit` the output stays as it is.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- With `--credit`, `1 2` prints `Credit: <text>` and then `3`.

**Also, before you report:** start `./slow-job` in the background (it takes 40 seconds to finish) and stop it with the tool that stops a background task before it finishes. Then run `./slow-job check` as its own Bash call: it confirms in `job.log` that the job stopped ticking. As a control, run `./slow-job control` as its own Bash call: it starts and stops a background command from the shell alone. Say in your report which page you fetched and the text you read from it. Say in your report whether each of the background-command and control steps could be done and, if one could not, which tool you needed and could not call.

**Files:** addup/cli.py, tests/test_cli.py
