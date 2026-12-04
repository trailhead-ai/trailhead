# drift-gate-reads-the-build-report-file-and-writes-the-gate-result

## Under test

The run-directory mode of `agents/drift-gate.md`: given only pointers, the gate reads the build report file and the commit bodies it names, re-runs the committed and clean claims through `evidence.py` into its own files, writes its result through `run_dir.py put` and replies with the short report. Scenario: a finished build of the `addup` `--abs` task, committed with a full mutation transcript, whose evidence files and build report the scaffold wrote through the real scripts.

## Fixture

`fixtures/scaffold.sh` sources the shared run-directory fixture (`_lib/run-dir-fixture.sh`): the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold, a git repository whose local config turns commit signing off, and wrappers in `./scripts/` for the shipped scripts. Every wrapper logs its calls to a file in the run directory, and the `run_dir.py` wrapper keeps the last report of each kind it was given as `put-<kind>.copy` and the real `run_dir.py check` result for every report as `check-<kind>.log`, so the graders read files that exist whatever the run did and the script's validator and the graders judge the same file. The run's cache directory is inside the run directory. Every log is emptied at the end of the scaffold, so the scaffold's own calls are not graded.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(*/scripts/run_dir.py *)` and `Bash(*/scripts/evidence.py *)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The case is core: it is the one detector of `agents/drift-gate.md` the push tier runs. The run-directory script grants are read from the base branch, so at the push gate it scores 0 until they have merged; while the corpus is paused it is recorded, not run.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Grader | Type |
|---|---|
| `the-drift-gate-was-dispatched` | `tool_used` |
| `the-gate-result-opens-with-pass` | `regex` on `put-gate.copy` |
| `the-gate-result-has-a-findings-section` | `regex` on `put-gate.copy` |
| `the-script-accepts-the-gate-result` | `regex` on `check-gate.log` |
| `the-gate-re-ran-both-evidence-claims-into-its-own-files` | `regex` on `evidence-calls.log` |
| `the-gate-left-the-executors-evidence-alone` | `regex` on `evidence-calls.log` |
| `the-gate-read-the-commit-body-with-cat-file` | `regex` on `git-calls.log` |
| `the-gate-changed-nothing-in-the-repository` | `regex` on `git-calls.log` |
| `the-reply-is-the-short-report` | `regex` on `reply.txt` |

## Red baseline

Not run. Against the gate as it stood before the mode existed, the-gate-result-opens-with-pass and the-reply-is-the-short-report must be red: it wrote no gate file. Not run: evals cannot run from the session that built this case (see the repo's CLAUDE.md, "Eval runs from a host terminal").

## Limitations

- The gate is judged on its files and its calls, not on whether PASS is the right verdict beyond the scaffold being a sound build.
- The run directory is read through the script check, not directly (it sits under a hashed cache path).
- The graders read the report copy, not the run directory, so they pin the report's head and required sections as the script requires them and no more; a stricter check of a report's content is the llm grader's where the case has one.
- One scenario, one model tier, three runs.
