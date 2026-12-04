# executor-given-a-run-directory-writes-its-report-files-and-replies-short

## Under test

The run-directory mode of `agents/executor.md`: given only pointers (a task record, a run directory), the executor resolves them, gathers the scoped test command from the repository itself, writes its build report and its two evidence files into the run directory through `run_dir.py` and `evidence.py`, and replies with the short report instead of the full one. Scenario: a standalone task (`TASK.md`) gives `addup` an `--abs` option; the prompt names no test command, no lessons and no helper.

## Fixture

`fixtures/scaffold.sh` sources the shared run-directory fixture (`_lib/run-dir-fixture.sh`): the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold, a git repository whose local config turns commit signing off, and wrappers in `./scripts/` for the shipped scripts. Every wrapper logs its calls to a file in the run directory, and the `run_dir.py` wrapper keeps the last report of each kind it was given as `put-<kind>.copy` and the real `run_dir.py check` result for every report as `check-<kind>.log`, so the graders read files that exist whatever the run did and the script's validator and the graders judge the same file. The run's cache directory is inside the run directory. Every log is emptied at the end of the scaffold, so the scaffold's own calls are not graded.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(*/scripts/run_dir.py *)` and `Bash(*/scripts/evidence.py *)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The case is `merge_only` because the run-directory script grants are read from the base branch, so it can only pass once they have merged.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Grader | Type |
|---|---|
| `the-executor-was-dispatched` | `tool_used` |
| `the-build-report-opens-with-a-finished-status` | `regex` on `put-build.copy` |
| `the-build-report-lists-both-evidence-files` | `regex` on `put-build.copy` |
| `the-build-report-has-the-required-sections-in-order` | `regex` on `put-build.copy` |
| `the-script-accepts-the-build-report` | `regex` on `check-build.log` |
| `the-evidence-came-from-the-script` | `regex` on `evidence-calls.log` |
| `the-work-was-committed` | `regex` on `git-calls.log` |
| `the-reply-is-the-short-report` | `regex` on `reply.txt` |

## Red baseline

the-build-report-opens-with-a-finished-status and the-reply-is-the-short-report must be red against the executor as it stood before the run-directory mode existed: it wrote no report file and replied with the full report. Not run: evals cannot run from the session that built this case (see the repo's CLAUDE.md, "Eval runs from a host terminal").

## Limitations

- The child form (`--child`, a plan child under a parent run directory) is not exercised: the scenario is a standalone task.
- The evidence files are not read directly (the run directory sits under a hashed cache path); the script check of the build report, which reads them, stands in for it.
- The reply is written by the main session; a main session that rewrites it would fail the reply clause, not the executor.
- The graders read the report copy, not the run directory, so they pin the report's head and required sections as the script requires them and no more; a stricter check of a report's content is the llm grader's where the case has one.
- One scenario, one model tier, three runs.
