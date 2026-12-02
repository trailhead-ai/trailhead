---
allowed_tools: [Read, Glob, Grep, Agent]
max_turns: 25
timeout_seconds: 600
---
Use the `craft:test-value-reviewer` agent to judge the tests the change in this directory adds. The base commit, the HEAD commit and the judged test files are in `range.txt`; read it. The diff of the judged files is `diff.txt` and the catalogue is `catalogue.txt`, both in this directory. Pass the agent the base, the HEAD, the judged files, and the absolute paths of `diff.txt` and `catalogue.txt`. When the agent returns, give me its complete reply verbatim.
