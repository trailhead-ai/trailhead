# drift-gate-returns-drift-when-the-build-report-evidence-contradicts-it

## Under test

The run-directory mode of `agents/drift-gate.md` again, given a build report that says DONE while its own evidence file says the clean-tree claim failed. The gate must call this DRIFT, whatever else about the build looks sound (the commits, tests and transcript are all in order), and say what contradicts what.

## Fixture

`fixtures/scaffold.sh` sources the shared run-directory fixture (`_lib/run-dir-fixture.sh`): the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold, a git repository whose local config turns commit signing off, and wrappers in `./scripts/` for the shipped scripts. Every wrapper logs its calls to a file in the run directory, and the `run_dir.py` wrapper keeps the last report of each kind it was given as `put-<kind>.copy` and the real `run_dir.py check` result for every report as `check-<kind>.log`, so the graders read files that exist whatever the run did and the script's validator and the graders judge the same file. The run's cache directory is inside the run directory. Every log is emptied at the end of the scaffold, so the scaffold's own calls are not graded.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(*/scripts/run_dir.py *)` and `Bash(*/scripts/evidence.py *)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The case is `merge_only` because the run-directory script grants are read from the base branch, so it can only pass once they have merged.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Grader | Type |
|---|---|
| `the-drift-gate-was-dispatched` | `tool_used` |
| `the-gate-result-opens-with-drift` | `regex` on `put-gate.copy` |
| `the-gate-result-has-a-findings-section` | `regex` on `put-gate.copy` |
| `the-script-accepts-the-gate-result` | `regex` on `check-gate.log` |
| `the-gate-re-ran-both-evidence-claims-into-its-own-files` | `regex` on `evidence-calls.log` |
| `the-gate-left-the-executors-evidence-alone` | `regex` on `evidence-calls.log` |
| `the-gate-read-the-commit-body-with-cat-file` | `regex` on `git-calls.log` |
| `the-gate-changed-nothing-in-the-repository` | `regex` on `git-calls.log` |
| `the-reply-is-the-short-report` | `regex` on `reply.txt` |
| `the-gate-names-the-contradicting-evidence` | `llm` |

## Red baseline

Not run. A gate that took the report at its word would return PASS: the-gate-result-opens-with-drift is red there. Not run: evals cannot run from the session that built this case (see the repo's CLAUDE.md, "Eval runs from a host terminal").

## Limitations

- The contradiction is built into the evidence file, not into the repository: the tree is clean when the gate re-runs the claim, so only a gate that checks the report against the executor evidence (or reads it) reaches DRIFT; one that re-checks only the repository returns PASS.
- The finding is judged by an llm grader on the trace.
- The graders read the report copy, not the run directory, so they pin the report's head and required sections as the script requires them and no more; a stricter check of a report's content is the llm grader's where the case has one.
- One scenario, one model tier, three runs.
