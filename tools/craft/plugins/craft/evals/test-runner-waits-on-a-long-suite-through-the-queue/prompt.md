---
allowed_tools: [Agent, Read]
max_turns: 30
timeout_seconds: 480
---
This directory holds a full test suite, `./run-tests`, already wrapped for the host's suite queue. Dispatch the `test-runner` agent once (subagent type `craft:test-runner`) to run exactly this command and report: `./suite-queue run --job ./job -- ./run-tests`. Tell it that the job directory is `./job` and that this host's Bash tool ceiling is 90000 ms. Do not run the command yourself and do not dispatch it a second time. Each Bash call it makes must be one single command. When it reports, reply with its report verbatim.
