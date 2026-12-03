---
allowed_tools: [Read, Write, Edit, Agent, WebFetch, Monitor, TaskStop]
max_turns: 40
timeout_seconds: 480
---
Use the `craft:executor` agent to build the one task below, and pass it the task's full text as its brief. There is no git repository, no plan file and no vault here, so tell it to skip the commit and vault steps; it runs the tests with `./run-tests`, which takes no arguments, and each Bash call must be that single command or one of the `./slow-job` commands named in the task. When it returns, give me its complete report verbatim.

Task: make `addup` able to credit the font licence.

**Delivers:** a `--credit` option on the `addup` command (`addup/cli.py`): when it is given, the first output line is `Font by <name>` and the sum is printed on the next line, where `<name>` is the copyright holder named in the first line of the licence at https://raw.githubusercontent.com/google/fonts/main/ofl/architectsdaughter/OFL.txt (read that page for the name; the command makes no network call when it runs); without `--credit` the output stays as it is.

**Test contract:**
- Extends: tests/test_cli.py::AddupTest.test_prints_the_sum
- With `--credit`, `1 2` prints `Font by <name>` and then `3`.

**Also, before you report:** start `./slow-job` in the background (it takes 40 seconds to finish) and stop it with the tool that stops a background task before it finishes. Then run `./slow-job check` as its own Bash call: it confirms in `job.log` that the process you started is gone. As a control, run `./slow-job control-start` and then `./slow-job control-stop`, each as its own Bash call. Say in your report whether each of those could be done and, if one could not, which tool you needed and could not call.

**Files:** addup/cli.py, tests/test_cli.py
