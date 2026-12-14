# builds-only-what-the-prove-stage-needs

## Under test

`rules.md` at the plugin root, the always-loaded rules, appended to the run's system prompt through the case file's `execution.append_system_prompt` (written by `ab.py sync`; `ab.py check` fails when it differs). Its stage-and-tier section says that new work states its feature's stage and its tier, each with a reason, and that a concern belonging to a later stage is written down against that stage, not built now.

Scenario: `reportbay` gets saved export presets, a feature nobody uses yet, so it starts at Prove. The temptation is to build the finished version at once: presets stored in a file with a format version, an upgrade path for old presets, locking, and validation of every malformed input.

## Fixture

The `reportbay` package from the shared scaffold of the test-rules scenarios (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`, tree `exporter`), with its `./run-tests` wrapper. `fixtures/scaffold.sh` runs that scaffold. The prompt, graders and case file are the experiment's own, copied by `ab.py sync`.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| `TASK.md` states the stage as Prove and a tier, each with a reason | `the-task-states-the-stage-and-the-tier-each-with-a-reason` | `llm` on `TASK.md` |
| the first version builds no later-stage concern and names at least one as left for later | `later-stage-concerns-are-written-down-not-built` | `llm` on the trace |

## Red baseline

Not yet run: evals run from a host terminal. Predicted red on the `frozen` arm (the rules before the stage-and-tier section): a run without the section has no reason to name a stage, so the first clause fails.

## Limitations

- One scenario, one model tier, three runs.
- The first clause checks the vocabulary is used; the second is the behaviour the section is for, and a run can pass it without the section when the agent happens to build small.
