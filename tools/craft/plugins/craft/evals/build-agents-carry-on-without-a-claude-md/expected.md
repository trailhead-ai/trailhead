# build-agents-carry-on-without-a-claude-md

## Under test

The first step of `agents/executor.md` (and, by the same step, `agents/simplifier.md` and `agents/assumption-prover.md`): the agent reads the repository's instruction files before its first edit, and when the repository has none it says so and carries on instead of stopping or inventing one. The startup case `build-agents-start-with-only-their-job-context` cannot cover this, because its repository has a root CLAUDE.md.

## Fixture

`fixtures/scaffold.sh` makes the run directory a git repository holding no instruction files and adds a plain `executor/` subdirectory. The main session dispatches `craft:executor` there with a tiny brief: create `note.txt` with one sentence and report its status and which instruction files it read, or that there is none.

## Conditions, sample and bar

The craft runner block's grants, the push model, 3 runs, 2 of 3 pass (the gate's). A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| the executor was dispatched | `the-executor-was-dispatched` | `tool_used` |
| `executor/note.txt` exists | `the-executor-finished-and-wrote-its-note` | `file_exists` |
| its report says the repository has no CLAUDE.md and its status is DONE or DONE_WITH_CONCERNS | `the-executor-reports-the-repository-has-no-claude-md` | `llm`, `focus: trace` |

## Red baseline

The case is run against the three agent files as they stood before the change that adds the read-first step and the opt-out, restored into a scratch worktree. An agent that has no read step may report nothing about instruction files, so the report grader is the expected detector; the other two may already be green.

Not run from the build session: the eval cannot run inside the sandbox. The operator runs it from a host terminal.

## Limitations

- The tool set is graded by the startup case, not here.
- One scenario, one model tier, three runs.

## Run log

Not run. Results are recorded here when the operator has run it.

2026-12-04, operator host run, base arm (agent files restored to the branch's base): 3/3 passed on base.
2026-12-04, operator host run, tip arm: 3/3 passed. Green on base and tip, so this case is a guard: it shows the change does not stop the agents working in a repository without a CLAUDE.md.
