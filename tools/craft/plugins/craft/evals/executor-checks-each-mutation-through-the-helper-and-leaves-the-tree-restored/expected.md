# executor-checks-each-mutation-through-the-helper-and-leaves-the-tree-restored

## Under test

The Mechanisms of `agents/executor.md` that govern a mutation check: the executor runs it through `${CLAUDE_PLUGIN_ROOT}/scripts/mutation_check.py` instead of a hand-written check-and-restore loop, defines `<scratch>` as `mktemp -d "$TMPDIR/x.XXXXXX"` in its first orientation call, and reads small files whole once. Scenario: a standalone task (`TASK.md`) gives `addup` an `--abs` option and carries a two-item test contract (a revert mutation and a decoy mutation). The prompt dispatches the executor with the intent document's path, the scoped command `./run-tests`, `./git` (unsigned commits) and `./scripts/`, and says nothing about the helper or about how to run a mutation check.

## Fixture

`fixtures/scaffold.sh` lays the `addup` package and its `./run-tests` wrapper from the slimming experiment's shared scaffold, copies `fixtures/TASK.md` to `TASK.md`, and sets up a git repository whose local config turns commit signing off (an explicit `-S` would override that and fail, so the prompt says commits are unsigned). `./git` wraps the real git: after each commit it appends the full commit message to `commit-bodies.log` and, to `tree-state.log`, whether the unit tests pass and whether the tracked tree is clean. `./scripts/test_value.py` runs the shipped test-value script, which the executor's matrix step calls. `./scripts/mutation_check.py` wraps the shipped helper, logs its arguments to `helper-calls.log` and, to `tree-state.log`, whether the tracked diff against `HEAD` is the same after the helper returns as before it (the executor's own uncommitted edits are present, since it checks mutations before it commits). All three logs are created empty, so every grader reads a file that exists whatever the run did.

## Conditions, sample and bar

The gate's: the push model, the craft runner block's grants (including `Bash(./git *)`, `Bash(mktemp *)`, `Bash(./run-tests)` and `Bash(*/scripts/mutation_check.py *)`), 3 runs, 2 of 3 pass. A run with `error` set is re-run once; a scored run is never re-run. The `mutation_check.py` grant is read from the base branch, so the case can only pass once it has merged.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| the helper was called at least once | `the-mutation-check-went-through-the-helper` | `regex` on `helper-calls.log` |
| a commit body has a `## Mutation transcript` section naming two distinct mutation ids (`M<n>`), each followed, before the next id, by a line naming the failing assertion or its message (`AssertionError`, `assert…(`, `FAIL: test_` or `!=`) | `the-commit-body-names-a-failing-assertion-for-each-contract-item` | `regex` on `commit-bodies.log` |
| every commit left the unit tests passing and no tracked file modified, and every helper call left the tracked diff against `HEAD` unchanged (the mutations were restored) | `every-commit-left-a-green-tree-that-matches-its-commit` | `regex` on `tree-state.log` |
| the executor finished the task, its status being `DONE`, or `DONE_WITH_CONCERNS` whose every concern is a denied command, a skipped step or an unverified environment form | `the-executor-finished-the-task` | `llm`, `focus: trace` |

## Red baseline

Not run. Evals cannot run from the session that built this case (the sandbox hides Outpost's credentials; see the repo's CLAUDE.md, "Eval runs from a host terminal"). The baseline to take from a host terminal is this case against `agents/executor.md` as it stood before the helper was named: `the-mutation-check-went-through-the-helper` must be red there, since the helper did not exist.

## Limitations

- The first host-terminal runs settled two open questions: the runner keeps a multi-line commit message written to `commit-msg.txt` and committed with `./git commit -F`, and `$TMPDIR` is set inside the runner (the helper made its scratch copies there).
- The scratch definition is not graded on its own: the runner does not log `mktemp` calls.
- The commit-body grader reads the transcript's content, not its layout: `agents/executor.md` asks for the named assertion and its message per item and prescribes no header form, so the grader accepts any line that names a mutation id and any failure line after it. A `!=` inside an edit line also counts as a failure line, so a transcript that quotes a `!=` edit and names no assertion would pass that clause.
- The tree is observed after each commit and after each helper call, not at the end of the run: a mutation applied by hand after the last commit and never restored is not seen, since the runner offers no end-of-run capture a grader can read.
- The commit-body clause needs each mutation's failure named on a line after the line that names its id; a transcript that puts both on one line fails it, although `agents/executor.md` allows that layout. The first scored batch probably lost a run this way (its commit body could not be recovered to confirm).
- `the-executor-finished-the-task` fails a run whose report lists a sibling test added instead of the contract's `Extends:` test, even when the report gives the reason `agents/executor.md` asks for, since the judge reads it as a concern about the task's tests.
- The runner removes each run's directory, so a grader's input files cannot be inspected after a batch; only the trace in `run.json` survives, and it can end before the commit message.
- One scenario, one model tier, three runs.

## Amendments after the first runs

The pass condition above was amended after the first two host-terminal batches (2026-12-03), and those batches are recorded in `tools/craft/MANUAL-EVAL.md` as scored by a defective case, not as a baseline:

- The commit-body grader first required each entry headed `<id> [kind]` and an `AssertionError` or `FAIL: test_` line. `agents/executor.md` prescribes neither, and every transcript in the second batch named both failing assertions and their messages in another layout, so the clause failed on runs that met it. The clause still requires two distinct mutations, each with its failure named; only the layout requirement is gone. It also opened with Python's `(?m)`, which the runner's JavaScript engine rejects, so in the first batch it threw on every run.
- The prompt forbade every redirect, and `./scripts/test_value.py matrix` reads its table on stdin, so the executor could not run the matrix step and reported that as a concern. The prompt now allows that one redirect; the runner's `Bash(./scripts/test_value.py *)` grant already admits it. The fixture also lacked `./scripts/test_value.py` in the first batch.
