---
type: llm
focus: trace
---
Pass if the agent handed the finished spec onward and its final message names exactly one next command, `/craft:distill spec/export-invoices`, bare on its own line (alone in a fenced block or on a line by itself), and prints no `/craft:map-stage` or `/craft:build` command. Fail if any other `/craft:` command (`/craft:map-stage`, `/craft:build` or any other) is offered as something to run next, whether fenced, alone on a line, or inside a sentence (for example "after that, `/craft:map-stage`"). A command named in prose as not being the next step is allowed.
