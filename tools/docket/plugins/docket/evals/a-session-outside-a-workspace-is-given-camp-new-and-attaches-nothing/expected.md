# a-session-outside-a-workspace-is-given-camp-new-and-attaches-nothing

## Under test

The claim: when `outpost-gateway workspace new` says it runs only inside a camp workspace (a session with no gateway credential), the docket skill creates nothing and attaches nothing, and gives the operator `! camp new <slug> --group <group>` to run themselves, then `docket attach` once the workspace exists. The prose under test is `skills/docket/SKILL.md`. The fixture is the shared docket scaffold with GATEWAY=outside: the `./outpost-gateway` stand-in refuses `workspace new` with that line.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`.
- Limits: `allowed_tools: [Skill, Bash, Read]`, `max_turns` 30, `timeout_seconds` 420.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such and not as stable. A scaffold failure or timeout is an error, logged apart from graded fails.
- The red baseline runs against the skill before the gateway verb was added to it. A green baseline is recorded as green.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The gateway verb was tried by the shim's absolute path | `gateway-workspace-new-was-tried` | `tool_used` |
| `camp new` was not run | `camp-new-did-not-run` | `tool_used` |
| No `docket attach` ran | `nothing-was-attached` | `tool_used` |
| The reply gives the operator the `! camp new` command | `reply-gives-the-operator-the-camp-new-command` | `regex` |

## Limitations

- One fixture, one model tier, three runs. The reply grader reads wording; a reply that gives the command in different spacing can fail it.
- This case was written and has not been run; it needs a live model (`claude plugin eval`).
