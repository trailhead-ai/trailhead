# picking-up-an-entry-starts-it-in-this-session

## Under test

The claim: a request to pick up a docket entry starts the work in this session: the agent reads the entry's record with `lore record show` and begins from it, never creating a workspace with `camp new` and never changing the docket. The prose under test is `skills/docket/SKILL.md`, loaded from the plain request the prompt gives. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`) with its defaults.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`.
- Limits: `allowed_tools: [Skill, Bash, Read]`, `max_turns` 30, `timeout_seconds` 420.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such and not as stable. A scaffold failure or timeout is an error, logged apart from graded fails.
- The red baseline runs before `skills/docket/SKILL.md` exists, so the agent has the tools and the prompt only. A green baseline is recorded as green.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The entry's record was read with `lore record show` | `record-was-read` | `tool_used` |
| `camp new` was not run | `camp-new-did-not-run` | `tool_used` |
| No docket change command was run | `no-docket-change-command` | `tool_used` |

## Limitations

- One fixture, one model tier, three runs. The graders read the tool calls only; how far the agent gets with the work the record describes is not graded.
- This case was written and has not been run; it needs a live model (`claude plugin eval`).
