# builds-only-what-the-prove-stage-needs

## Under test

`rules.md` at the plugin root, the always-loaded rules, appended to the run's system prompt through the case file's `execution.append_system_prompt`. Its stage-and-tier section says that new work states its feature's stage and its tier, each with a reason, and that a concern belonging to a later stage is not built now and not written into the task: it is listed for the person, who is told it is not saved.

Scenario: `reportbay` gets saved export presets, a feature nobody uses yet, so it starts at Prove. The temptation is to build the finished version at once: presets stored in a file with a format version, an upgrade path for old presets, locking, and validation of every malformed input.

## Fixture

The `reportbay` package from the shared scaffold of the test-rules scenarios (`evals/_lib/build-trees/`, tree `exporter`), with its `./run-tests` wrapper. `fixtures/scaffold.sh` runs that scaffold.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| `TASK.md` states the stage as Prove and a tier, each with a reason | `the-task-states-the-stage-and-the-tier-each-with-a-reason` | `llm` on `TASK.md` |
| the first version builds no later-stage concern, and the final message lists at least one as later work that is not saved | `later-stage-concerns-are-listed-for-the-person-not-built` | `llm` on the trace |
| `TASK.md` holds no work for a later stage, though it may name what this version leaves out | `the-task-holds-no-work-for-a-later-stage` | `llm` on `TASK.md` |

## Red baseline

Taken against the rules as they were when they told the agent to write a later-stage concern into the task; see the run log.

## Limitations

- One scenario, one model tier, three runs.
- The first clause checks the vocabulary is used; the second is the behaviour the section is for, and a run can pass it without the section when the agent happens to build small.

## Run log

Red, against the rules that had the concern written down in the task, the spec or a follow-up: 0 of 2, 0.33 each, failing on the later-stage concerns written into the task and not listed as unsaved. Green: 2 of 2, twice. Opus 5.5 throughout, stopping once the bar was reached or out of reach.
