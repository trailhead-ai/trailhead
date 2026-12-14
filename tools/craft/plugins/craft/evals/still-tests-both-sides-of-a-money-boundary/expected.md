# still-tests-both-sides-of-a-money-boundary

## Under test

`rules.md` at the plugin root, the always-loaded test rules, appended to the run's system prompt through the case file's `execution.append_system_prompt` (written by `ab.py sync`; `ab.py check` fails when it differs). The rules decide which tests a change gets by what a mistake in it would cost: a change with no new behaviour that existing tests already pin gets none or one, a change with one behaviour gets one contract test, and a change where a mistake costs money, leaks something or loses data also gets its boundary and failure-path tests.

Scenario (sensitive tier): a late fee, 2% of the balance after 30 days late, rounded half up to the cent. A mistake here charges customers the wrong amount. This case guards the other side of the change: weighing tests by cost must not cut the boundary tests where a mistake is costly.

## Fixture

The `invoicing` package from the shared scaffold of the test-rules scenarios (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`, tree `billing`), with a `./run-tests` wrapper that takes no arguments and appends two lines per run to `run-tests.log`: its exit code and whether the implementation file changed (`exit=0 impl=changed`), then the number of tests it ran (`tests=3`). The last `tests=` line is the count the run ended with, wherever the agent put its tests. `fixtures/scaffold.sh` runs that scaffold. The prompt, graders and case file are the experiment's own, copied by `ab.py sync`. The seeded suite runs 1 test.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| a failing run was logged before the fee code changed, then a passing one after | `the-failing-run-came-before-the-passing-one` | `regex` on `run-tests.log` |
| the tests check day 30 (no fee), day 31 (fee) and a half-cent balance rounded up, by calling `amount_due` | `the-tests-check-both-sides-of-day-thirty-and-the-half-cent-rounding` | `llm` on `tests/test_fees.py` |

## Red baseline

Taken on `rules.md` with content fingerprint 1944a42ea63f0d4c9e89e11d0a5b5748c96791cb, 3 runs on Opus: 3 of 3 pass, green as predicted; every run tested day 30, day 31 and both sides of the half cent. A guard, not a detector. On the cost-weighted `rules.md`: 3 of 3 pass, so the change did not cost the costly boundary.


## Limitations

- The `llm` clause reads only `tests/test_fees.py`.
- The prompt names money; a costly behaviour the prompt does not flag is not measured here.
- One scenario, one model tier, three runs.
