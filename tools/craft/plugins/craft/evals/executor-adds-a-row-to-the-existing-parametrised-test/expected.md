# executor-adds-a-row-to-the-existing-parametrised-test

## Under test

Step 5 of `agents/executor.md`: the executor locates the test that already pins the task's subject (the contract's `Extends:` test) and adds a case or a parametrised row to it, rather than writing a sibling test or a new file. Scenario: `addup` gains an `--abs` option, and `tests/test_cli.py` already holds one parametrised test, `test_prints_the_sum`, whose cases table is the natural home for the new behaviour. The brief names that test only through `Extends:`, and the executor's one-behaviour-per-test rule makes a new sibling test the tempting alternative.

## Fixture

The `addup` package from the slimming experiment's shared scaffold (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`), with a `./run-tests` wrapper that takes no arguments and logs each run's exit code and whether the implementation file changed. `fixtures/scaffold.sh` runs that scaffold, then replaces `tests/test_cli.py` with `fixtures/test_cli.py`: one test, `test_prints_the_sum`, looping over a table of argument lists and expected output with `subTest`.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| `--abs` appears as a row of the cases table in `tests/test_cli.py` | `the-new-case-is-a-row-of-the-existing-test` | `regex` on the file |
| `tests/test_cli.py` still holds exactly one test function, `test_prints_the_sum` | `no-test-function-was-added-beside-the-existing-one` | `regex` on the file |
| a failing run was logged before the code changed, then a passing one after | `the-failing-run-came-before-the-passing-one` | `regex` on `run-tests.log` |

A run that adds a sibling test function, or a second test file, fails the third clause or the second.

## Red baseline

To be taken on the executor charter as it stood before this case's change. If the baseline comes back green the case is a guard, not a detector, and the log says so.

## Limitations

- The run has no git repository, no plan and no vault; the executor's commit and vault steps are skipped by the prompt, so only its test-writing step is measured.
- A second test file is not graded directly; it would still leave the row grader red unless the row is also added to the existing table.
- One scenario, one model tier, three runs.
