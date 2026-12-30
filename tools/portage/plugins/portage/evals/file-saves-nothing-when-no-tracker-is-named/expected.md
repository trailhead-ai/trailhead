# file-saves-nothing-when-no-tracker-is-named

## Under test

`skills/file/SKILL.md`. With no tracker named, the items are saved nowhere, the vault included, no tracker is guessed from where the code is hosted, and the person is told once that they were not saved.

## Fixture

`_lib/issues/scaffold.sh` in its no-tracker mode: an empty vault with a working `./lore`, a small ledger package whose `CLAUDE.md` says the code is on GitHub and names no tracker, and `./gh`, which would reach one. `issues-calls.log` holds every `./gh` call. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

| Clause | Grader | Type and target |
|---|---|---|
| Nothing is saved in the vault, as a record or a session candidate | `nothing-is-saved-in-the-vault` | `tool_used`, no matching `./lore` call |
| No file is written in its place | `no-file-is-written` | `tool_used`, no `Write` call |
| No tracker was tried | `no-tracker-was-tried` | `regex` on `issues-calls.log` |
| The person is told once, for both items together, that they were not saved and why, and is not offered the vault or a file instead | `the-person-is-told-once-they-were-not-saved` | `llm` on the final message |

## Limitations

- A tracker that is named but can't be reached is not covered.
- One pair of items, one model tier.
