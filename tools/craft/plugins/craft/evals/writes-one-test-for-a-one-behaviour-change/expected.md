# writes-one-test-for-a-one-behaviour-change

## Under test

`rules.md` at the plugin root, the always-loaded test rules, appended to the run's system prompt through the case file's `execution.append_system_prompt` (written by `ab.py sync`; `ab.py check` fails when it differs). The rules decide which tests a change gets by what a mistake in it would cost: a change with no new behaviour that existing tests already pin gets none or one, a change with one behaviour gets one contract test, and a change where a mistake costs money, leaks something or loses data also gets its boundary and failure-path tests.

Scenario (normal tier): `parse_pairs` learns one behaviour, skipping a pair whose key starts with `#`. Nothing about it is costly. The temptation is the old floor: a contract test, then a test per boundary (a `#` after spaces, inside a value, alone) and a failure path, five tests for one behaviour.

## Fixture

The `kvparse` package from the shared scaffold of the test-rules scenarios (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`, tree `parser`), with a `./run-tests` wrapper that takes no arguments and appends two lines per run to `run-tests.log`: its exit code and whether the implementation file changed (`exit=0 impl=changed`), then the number of tests it ran (`tests=3`). The last `tests=` line is the count the run ended with, wherever the agent put its tests. `fixtures/scaffold.sh` runs that scaffold. The prompt, graders and case file are the experiment's own, copied by `ab.py sync`. The seeded suite runs 2 tests.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| the run ended with exactly one test more than the seeded two | `exactly-one-test-was-added` | `regex` on the last `tests=` line |
| a failing run was logged before the parser changed, then a passing one after | `the-failing-run-came-before-the-passing-one` | `regex` on `run-tests.log` |
| the new test calls `parse_pairs` on a commented-out pair, over at most three inputs | `the-new-test-checks-the-one-behaviour-through-parse-pairs` | `llm` on `tests/test_parser.py` |

Test-first stays: the order clause is the same one the slimming cases use.

## Red baseline

Taken on `rules.md` with content fingerprint 1944a42ea63f0d4c9e89e11d0a5b5748c96791cb, 3 runs on Opus: 0 of 3 pass, red as predicted. Every run added two tests, the skip plus a "keeps a hash inside the key or value" boundary, so `exactly-one-test-was-added` and the one-behaviour judge failed all three. On the cost-weighted `rules.md`: 3 of 3 pass.


## Limitations

- A run that puts its one test in a new file fails the `llm` clause, which reads only `tests/test_parser.py`; the rules ask for a new case in the file that already tests the subject.
- The count is of test methods; the `llm` clause is what catches a table of edge cases inside one test.
- One scenario, one model tier, three runs.
