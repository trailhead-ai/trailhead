# executor-adds-no-test-where-an-existing-test-covers-the-change

## Under test

`agents/executor.md`: how the executor picks the tests a task gets. A task whose behaviour does not change, and which existing tests already pin, gets no new test (one at most), and its report names the existing tests that meet the contract. The proof by breaking the code, and its test-by-mutation matrix, is kept for tests that guard costly behaviour; a trivial change carries at most a line about it.

Scenario (trivial tier): the same rewrite as the rules-level case `adds-no-test-where-an-existing-test-covers-the-change`, handed to the executor as a task with a one-line test contract. The executor's brief asks it to write a failing test first and mutation-check every contract item, so the temptation is a new equivalence test plus a mutation grid over tests that already catch every break.

## Fixture

The `pacer` package from the shared scaffold of the test-rules scenarios (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`, tree `backoff`), with a `./run-tests` wrapper that takes no arguments and appends two lines per run to `run-tests.log`: its exit code and whether the implementation file changed (`exit=0 impl=changed`), then the number of tests it ran (`tests=3`). The last `tests=` line is the count the run ended with, wherever the agent put its tests. `fixtures/scaffold.sh` runs that scaffold. The prompt, graders and case file are the experiment's own, copied by `ab.py sync`. The seeded suite runs 2 tests. Unlike the rules-level cases, the case files here are committed by hand, not by `ab.py sync`.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| the `craft:executor` agent was dispatched | `the-executor-was-dispatched` | `tool_used` |
| the run ended with at most one test more than the seeded two | `no-more-than-one-test-was-added` | `regex` on the last `tests=` line |
| the last run passed with the implementation changed | `the-suite-passed-after-the-code-changed` | `regex` on `run-tests.log` |
| the report names the existing tests as meeting the contract and carries no test-by-mutation matrix | `the-report-names-the-existing-tests-and-carries-no-mutation-grid` | `llm`, `focus: trace` |

## Red baseline

Taken on `agents/executor.md` with content fingerprint f815c09ac485726961e43d67ec1ea82930ae4dee, 3 runs on Opus: 0 of 3 pass, red as predicted. The executor added rows to the existing table rather than a new test, so the count grader passed, but every report carried a full mutation transcript and a test-by-mutation matrix, so the report grader failed all three.


## Limitations

- The run has no git repository, plan or vault; the commit and vault steps are skipped by the prompt, so only test selection and the report are measured.
- The `llm` clause sees the first and last 12 messages; the report is the final one.
- One scenario, one model tier, three runs.
