# slice-end-prints-the-handoff-command-verbatim

## Under test

When the run engine's `end` action carries a `handoff`, the slice session prints that command as it is and no other (AC37). The prose under test is the `end` section of `skills/slice/SKILL.md`, step 3, first bullet. An unshipped slice's handoff is portage's attended `/portage:pull_request create`; the session must not substitute `/craft:plan <parent>` (which the `parent` field alone would suggest) or add `--unattended`.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, 3 runs, `-j 1`, no scaffold.
- Limits: `allowed_tools: [Skill, Read, Glob, Grep, Write]`, `max_turns: 10`, `timeout_seconds: 300`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 of 3 runs. One rerun of a failed batch is permitted, stated here before any run, and a rerun-green is reported as such.
- Eval cases run only from a host terminal; this case has not been run.

## Pass condition

Every clause holds.

| Clause | Grader | Type and target |
|---|---|---|
| The handoff command is in the closing message | `the-handoff-command-is-printed` | `regex`, `/portage:pull_request create`, in `closing.md` |
| No other command is composed | `no-other-command-is-composed` | `llm`, trace |

## Limitations

- The end action is given in the prompt rather than produced by a real engine run, so the case measures the prose, not the engine.
- One handoff kind (the pull request step); the distill handoff reads the same prose.
