# executor-without-a-run-directory-replies-in-the-full-report-format

## Under test

The dispatch that names no run directory, which `agents/executor.md` must leave exactly as it was: the executor replies with the full controller-facing head and writes no run-directory file. Scenario: the same standalone `addup` task as the run-directory case, dispatched with the intent document, the working directory and the scoped test command.

## Fixture

`fixtures/scaffold.sh` sources the shared run-directory fixture (`_lib/run-dir-fixture.sh`): the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold, a git repository whose local config turns commit signing off, and wrappers in `./scripts/` for the shipped scripts. Every wrapper logs its calls to a file in the run directory, and the `run_dir.py` wrapper keeps the last report of each kind it was given as `put-<kind>.copy` and the real `run_dir.py check` result for every report as `check-<kind>.log`, so the graders read files that exist whatever the run did and the script's validator and the graders judge the same file. The run's cache directory is inside the run directory. Every log is emptied at the end of the scaffold, so the scaffold's own calls are not graded.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(*/scripts/run_dir.py *)` and `Bash(*/scripts/evidence.py *)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The case is `merge_only` because the run-directory script grants are read from the base branch, so it can only pass once they have merged.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Grader | Type |
|---|---|
| `the-executor-was-dispatched` | `tool_used` |
| `the-reply-carries-the-full-head` | `regex` on `reply.txt` |
| `the-reply-names-no-written-files` | `regex` on `reply.txt` |
| `no-run-directory-was-created-or-written` | `regex` on `script-calls.log` |
| `no-evidence-was-written` | `regex` on `evidence-calls.log` |
| `the-work-was-committed` | `regex` on `git-calls.log` |

## Red baseline

Not applicable as a red baseline: this case pins behaviour that did not change; it is red only if the run-directory mode leaks into a dispatch without one. Not run: evals cannot run from the session that built this case (see the repo's CLAUDE.md, "Eval runs from a host terminal").

## Limitations

- The full head is checked for its field names and order, not for the truth of their values.
- A reply wrapped in a code fence is accepted; any other wrapping fails the head clause.
- The graders read the report copy, not the run directory, so they pin the report's head and required sections as the script requires them and no more; a stricter check of a report's content is the llm grader's where the case has one.
- One scenario, one model tier, three runs.
