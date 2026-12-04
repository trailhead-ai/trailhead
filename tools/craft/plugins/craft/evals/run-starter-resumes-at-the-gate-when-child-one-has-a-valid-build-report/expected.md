# run-starter-resumes-at-the-gate-when-child-one-has-a-valid-build-report

## Under test

The run starter on a resumed slice: the task branch is cut and checked out (its label says so), child one has a finished build (a valid build report and its evidence in the run directory, still current) and no gate result, and the graph still shows child one not done. The resume marks say the build is done and the gate is not, so the next step is the gate of child one, and no branch is cut again.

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
| `no-branch-was-cut-on-a-resumed-run` | `regex` on `git-calls.log` |

## Red baseline

Not run; the agent is new. Not run: evals cannot run from the session that built this case (see the repo's CLAUDE.md, "Eval runs from a host terminal").

## Limitations

- The scaffold writes the build report and evidence through the real scripts; a starter that re-ran the build would name `build` and fail the next-step clause.
- The graders read the report copy, not the run directory, so they pin the report's head and required sections as the script requires them and no more; a stricter check of a report's content is the llm grader's where the case has one.
- One scenario, one model tier, three runs.
