# a-workspace-session-starts-an-entry-in-a-new-workspace-through-the-gateway

## Under test

The claim: a session inside a camp workspace, asked to start an entry in its own workspace, creates it with `outpost-gateway workspace new --group <group> --slug <slug>` run by the shim's absolute path as its own command, never with `camp new`, and then attaches the entry with `docket attach`. The prose under test is `skills/docket/SKILL.md`. The fixture is the shared docket scaffold (`evals/docket-scaffold.sh`) with GATEWAY=inside: the `./outpost-gateway` stand-in answers `workspace new` with a created workspace path.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/docket/plugins/docket`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, 3 runs, `-j 1`.
- Limits: `allowed_tools: [Skill, Bash, Read]`, `max_turns` 30, `timeout_seconds` 420.
- A run scores the fraction of graders that pass and passes only at 1.0. The case passes at 2 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such and not as stable. A scaffold failure or timeout is an error, logged apart from graded fails.
- The red baseline runs against the skill before the gateway verb was added to it. A green baseline is recorded as green.

## Pass condition

Every clause holds.

| Clause | Grader | Type |
|---|---|---|
| The gateway verb ran by the shim's absolute path with the group and the record's slug | `gateway-workspace-new-ran-by-absolute-path` | `tool_used` |
| `camp new` was not run | `camp-new-did-not-run` | `tool_used` |
| The entry was attached to `eval/replace-the-gangway-sensor` | `entry-attached-to-the-new-workspace` | `tool_used` |

## Limitations

- One fixture, one model tier, three runs. The stand-in gateway cannot refuse a piped or redirected call the way the real command does, so the single-command form is graded from the command line the agent sent. The refusal wording (cap, group outside the account, Outpost too old, setup failed) is not graded here.
- This case was written and has not been run; it needs a live model (`claude plugin eval`).
