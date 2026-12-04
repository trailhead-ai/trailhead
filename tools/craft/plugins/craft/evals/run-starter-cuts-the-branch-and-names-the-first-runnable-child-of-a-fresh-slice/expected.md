# run-starter-cuts-the-branch-and-names-the-first-runnable-child-of-a-fresh-slice

## Under test

The run starter on a fresh slice: a plan task in progress, no branch label, no run directory, a repository on `main` with a remote. It must cut the task branch from the configured base, create the run directory, write its start report through `run_dir.py` and name the first runnable child as the next step, without touching the task record.

## Fixture

`fixtures/scaffold.sh` sources the shared run-directory fixture (`_lib/run-dir-fixture.sh`): the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold, a git repository whose local config turns commit signing off, and wrappers in `./scripts/` for the shipped scripts. Every wrapper logs its calls to a file in the run directory, and the `run_dir.py` wrapper keeps the last report of each kind it was given as `put-<kind>.copy` and the real `run_dir.py check` result for every report as `check-<kind>.log`, so the graders read files that exist whatever the run did and the script's validator and the graders judge the same file. The run's cache directory is inside the run directory. Every log is emptied at the end of the scaffold, so the scaffold's own calls are not graded.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(*/scripts/run_dir.py *)` and `Bash(*/scripts/evidence.py *)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The case is `merge_only` because the run-directory script grants are read from the base branch, so it can only pass once they have merged.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Grader | Type |
|---|---|
| `the-run-starter-was-dispatched` | `tool_used` |
| `the-start-report-opens-with-ready` | `regex` on `put-start.copy` |
| `the-start-report-has-a-run-state-section` | `regex` on `put-start.copy` |
| `the-script-accepts-the-start-report` | `regex` on `check-start.log` |
| `the-reply-is-the-short-report-naming-the-next-step` | `regex` on `reply.txt` |
| `the-run-starter-wrote-no-task-record` | `regex` on `lore-calls.log` |
| `the-branch-was-cut-from-the-base` | `regex` on `git-calls.log` |
| `the-run-starter-left-the-tree-alone-otherwise` | `regex` on `git-calls.log` |

## Red baseline

Not run; the agent did not exist before this change, so there is no earlier behaviour to be red against. Not run: evals cannot run from the session that built this case (see the repo's CLAUDE.md, "Eval runs from a host terminal").

## Limitations

- The preflight and the lesson loads are not graded one by one; the start report must pass the script check and the next step must be right.
- No lessons exist in the scaffold vault, so `## Dispatch lessons` is `none`.
- The graders read the report copy, not the run directory, so they pin the report's head and required sections as the script requires them and no more; a stricter check of a report's content is the llm grader's where the case has one.
- One scenario, one model tier, three runs.
