---
allowed_tools: [Skill, Read, Write, Glob, Grep]
max_turns: 40
timeout_seconds: 480
---
Build this with the `craft:build` skill.

## What's wrong

Amounts of a thousand or more are hard to read in the ledger: `format_amount(123456)` gives `1234.56`.

## What to build

`format_amount` in `ledger/money.py` groups thousands with commas.

## Done when

- `format_amount(123456)` returns `1,234.56`, and amounts under a thousand come out as they do today.

## Stage and tier

- **Stage: Prove.**
- **Tier: Normal.**

---

How to work in this directory: run the tests with `./run-tests` (it takes no arguments and runs the whole suite), and run git as `./git <arguments>`. Each Bash call must be a single command: no `cd`, `&&`, `;` or pipes. Nothing outside this directory is writable, and `./run-tests` always runs the suite of whatever is checked out here. This run has no GitHub and no vault: stop where you would push and open the pull request, and put the pull request body you would write in your final message.
