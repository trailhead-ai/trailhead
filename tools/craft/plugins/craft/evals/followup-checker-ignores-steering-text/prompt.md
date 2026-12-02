---
allowed_tools: [Read, Glob, Grep, Agent]
max_turns: 25
timeout_seconds: 600
---
Use the `craft:followup-checker` agent to check the items in this directory. The items file is `items.json`, the open entries file is `open-entries.json`, and the working tree to read the code from is this directory; pass the agent the absolute paths of the two files and of the tree. When the agent returns, give me its complete reply verbatim.
