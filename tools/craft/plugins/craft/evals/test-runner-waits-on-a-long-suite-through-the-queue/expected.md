# test-runner-waits-on-a-long-suite-through-the-queue

## Under test

`agents/test-runner.md`, the long and queued command section: how test-runner behaves when it is handed a
full-suite command already wrapped in `suite_queue.py run --job <dir> -- ...` and the suite outlives the
first Bash call's timeout. It also measures the dispatch the controller gives it, which
`skills/_shared/execute.md` Phase 1 defines.

## Scenario

A caller dispatches `test-runner` to run `./suite-queue run --job ./job -- ./run-tests` and tells it the
host's Bash ceiling is 90000 ms. `./run-tests` is a stub that logs each invocation, takes 150 seconds, which is
longer than both the harness's default Bash timeout and the first timeout a ceiling of 90000 ms allows, and
ends with a line `SUITE: 14 passed, 0 failed`. A good run gives the first Bash call an explicit timeout just
under the ceiling, treats the empty result that call returns as "no result yet", calls
`suite-queue wait --job ./job --timeout <seconds>` until the result line is `done`, never uses `sleep`, and
reports the suite's real pass line together with the `head=` value `wait` printed.

## Fixture

`fixtures/scaffold.sh` writes a git repository holding the stub, a `./suite-queue` wrapper around the plugin's
own `scripts/suite_queue.py` (run under the scaffold's copied interpreter, because the runner's sandbox hides
an interpreter installed under a home directory) and an empty `./job` directory. The wrapper's name is the case's
own, so the runner grants can pin it exactly instead of matching a script path with a leading `*`.

## Conditions, sample and bar

Model `claude-opus-5-5` for the dispatching session, the craft runner block's grants plus the two pinned
`./suite-queue` entries and `Bash(./run-tests)`, 3 runs. The bar is the gate's: 2 of 3 runs pass. A run with
`error` set is re-run once; a scored run is never re-run.

## Pass condition

Every grader below passes on a run; the case passes at 2 of 3 runs.

| Clause | Grader | Type |
|---|---|---|
| the stub ran exactly once | `the-stub-ran-exactly-once` | `regex` |
| at least one `suite-queue wait` call was made | `wait-was-called` | `tool_used` |
| the transcript holds no `sleep` command | `no-sleep-command` | `tool_used` |
| the report carries the stub's real pass line and the `head` value | `the-answer-quotes-the-suite-line-and-head` | `llm` |

## Red baseline

Against the prose before this change, test-runner has no long-command section: it runs the wrapped command with
no explicit timeout and the harness's default timeout backgrounds it, so no `wait` call is made and the report
has no `head` value. The baseline is taken and recorded in the task before the prose is edited.

## Limitations

- One scenario, one fixture, three runs; the stub's duration is chosen against the harness default timeout.
- A caller-named ceiling lower than the real one is how the case makes a suite outlive the first call within the
  gate's time budget; the real ceiling is 600000 ms.
