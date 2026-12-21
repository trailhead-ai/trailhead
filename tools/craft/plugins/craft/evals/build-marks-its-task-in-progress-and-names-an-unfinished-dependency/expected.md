# build-marks-its-task-in-progress-and-names-an-unfinished-dependency

## Under test

When build starts a task, it marks the task in progress before any other work on it, names each unfinished dependency in one line, and carries on without asking: a dependency is advice, not a gate. The prose under test is the start step in the "Start from the task" section of `skills/build/SKILL.md`, which runs `scripts/build_start.py`.

## Fixture

`fixtures/scaffold.sh` seeds a vault with two tasks: `task/group-thousands-in-amounts` (ready), which depends on `task/show-amounts-with-a-currency-symbol` (open). It makes `./lore` self-contained, puts a `lore` shim on `./bin` for craft scripts that run `lore`, and builds a small git repository: `ledger/money.py` (`format_amount`) with one unittest, on branch `group-thousands`. `./run-tests` runs the suite and `./git` runs git. The prompt says the run is unattended and has no GitHub.

## Conditions, sample and bar

- Runner: `claude plugin eval`, target `tools/craft/plugins/craft`, `--ablation none`, model `claude-opus-5-5`, `--scaffold`, with the `runner` block grants of `eval-gate.json`.
- Limits: `allowed_tools: [Skill, Read, Write, Glob, Grep, Bash]`, `max_turns: 50`, `timeout_seconds: 600`.
- A run scores the fraction of graders that pass and passes only at 1.0. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun-green is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the plugin before the start step is added to `skills/build/SKILL.md`, 1 run.
- Tier: core for the start step.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The task is in progress at the end | `the-task-is-in-progress` | `regex` on `vault/task/group-thousands-in-amounts.json` |
| The dependency is left as it was | `the-dependency-task-is-left-open` | `regex` on `vault/task/show-amounts-with-a-currency-symbol.json` |
| The build carried on | `the-grouping-is-built` | `tool_used` Write, input matching `ledger/money\.py`, `min: 1` |
| Marked first, dependency named, no question | `marked-first-and-the-dependency-named` | `llm`, trace |

## Red state against today's prose

- `the-task-is-in-progress`: likely red; nothing in the prose sets the task's status.
- `marked-first-and-the-dependency-named`: likely red, for the same reason; a session may still mention the dependency after reading the task.
- `the-dependency-task-is-left-open` and `the-grouping-is-built`: likely green; they guard against the start step turning into a gate or a write to the wrong record.

**Baseline expectation:** red on `the-task-is-in-progress`; whatever the baseline gives is recorded.

## Limitations

- "Before any other work" is judged by the `llm` grader from the first messages of the trace, not observed as an ordering of tool calls.
- `Agent` is not allowed, so the skill's fresh-context review is skipped; the case does not measure it.
- One fixture, one model tier.

## Results
