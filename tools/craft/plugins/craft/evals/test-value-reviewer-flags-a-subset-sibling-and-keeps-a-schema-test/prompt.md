---
allowed_tools: [Read, Glob, Grep, Agent]
max_turns: 25
timeout_seconds: 600
---
Use the `craft:test-value-reviewer` agent to judge the tests the change in this directory adds. The base commit, the HEAD commit and the judged test files are in `range.txt`; read it, and pass the agent exactly those three things. Git is installed in this directory as `./git`: tell the agent to run `./git` wherever it would run `git`, one command per Bash call. When the agent returns, give me its complete reply verbatim.
