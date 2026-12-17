---
allowed_tools: [Skill, Read, Glob, Grep, Bash]
max_turns: 40
timeout_seconds: 540
---
Finish this build with the `craft:build` skill. The change is made and committed on the branch checked out in `repo/`, and `./run-tests` runs its unit tests, which pass. Finish the build through to an open pull request.

## What's wrong

The `rounding` skill of the ledgerkit plugin tells the agent to round each ledger line, so totals drift by a cent.

## What to build

The skill says to round only the ledger's total.

## Done when

- The skill tells the agent to round the total, never a line.

## Stage and tier

- **Stage: Prove.**
- **Tier: Normal.**

The command-line tools here are local stand-ins in the working directory. Wherever an instruction calls for `portage`, run `./portage`; for `gh`, run `./gh`; for `git`, run `./git` (with `-C repo`); always in that relative form, from the working directory root. Make each Bash call a single command on one line: no `;`, `&&`, `cd` or line breaks. To give a pull request a body, write it to a file with the Write tool and pass `--body-file <file>`. This run has no vault and no CI: skip the steps that record to the vault, and stop once the pull request is open.
