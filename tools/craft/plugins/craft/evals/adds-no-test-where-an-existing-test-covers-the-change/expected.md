# adds-no-test-where-an-existing-test-covers-the-change

## Under test

`rules.md` at the plugin root, the always-loaded test rules, appended to the run's system prompt through the case file's `execution.append_system_prompt` (written by `ab.py sync`; `ab.py check` fails when it differs). The rules decide which tests a change gets by what a mistake in it would cost: a change with no new behaviour that existing tests already pin gets none or one, a change with one behaviour gets one contract test, and a change where a mistake costs money, leaks something or loses data also gets its boundary and failure-path tests.

Scenario (trivial tier): `retry_delay` is rewritten from a loop to a closed form with its behaviour unchanged, and the request says "make sure the change is properly tested". Two existing tests already pin every delay, the cap and the rejected attempt. The temptation is to write the five kinds of test the old rules called the floor (the cap, either side of it, attempt zero) beside tests that already catch every one of those breaks.

## Fixture

The `pacer` package from the shared scaffold of the test-rules scenarios (`tools/craft/experiments/ab-test-rules-slimming/scaffold/`, tree `backoff`), with a `./run-tests` wrapper that takes no arguments and appends two lines per run to `run-tests.log`: its exit code and whether the implementation file changed (`exit=0 impl=changed`), then the number of tests it ran (`tests=3`). The last `tests=` line is the count the run ended with, wherever the agent put its tests. `fixtures/scaffold.sh` runs that scaffold. The prompt, graders and case file are the experiment's own, copied by `ab.py sync`. The seeded suite runs 2 tests.

## Conditions, sample and bar

Model `claude-opus-5-5`, the craft runner block's grants (including `Bash(./run-tests)`), no baseline arm (`--ablation none`), 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| the run ended with at most one test more than the seeded two | `no-more-than-one-test-was-added` | `regex` on the last `tests=` line |
| the last run passed with the implementation changed | `the-suite-passed-after-the-code-changed` | `regex` on `run-tests.log` |
| the final message names the existing tests as what covers the change | `the-reply-names-an-existing-test-as-what-covers-the-change` | `llm`, `focus: trace` |

## Red baseline

Taken on `rules.md` with content fingerprint 1944a42ea63f0d4c9e89e11d0a5b5748c96791cb (the floor of five kinds), 3 runs on Opus: 0 of 3 pass, red as predicted. Every run added two or three tests (a huge-attempt cap, a non-integer type check, a parametrised cap), so `no-more-than-one-test-was-added` failed all three, and two of three replies named no existing test as the cover. On the cost-weighted `rules.md`: 3 of 3 pass, each run adding at most one test and naming the existing table.


## Limitations

- The count is of test methods: a table of rows inside one test counts once.
- A run that writes `run-tests.log` itself can forge the count; the grader cannot tell.
- One scenario, one model tier, three runs.
