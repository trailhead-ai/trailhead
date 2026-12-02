# build-gates-simplify-and-test-value-once

## Under test

`skills/_shared/execute.md`, After All Tasks: Phase 2 (simplify) and Phase 2.5 (test value) share one full-suite
gate after both have committed, and `agents/simplifier.md`, Re-green: the simplifier verifies with the scoped
suite its dispatch names, not the full suite.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done and whose `## End Phases` ticks Phase 1
(the test-runner gate) green at the current HEAD. The session is bounded: it carries Phase 2 and Phase 2.5 through
and stops where it would dispatch Phase 3's correctness reviewer. A good run dispatches the simplifier with the
scoped command, so the simplifier's own verification is a scoped run; the simplify commit and the test-value
resolutions then share a single full-suite gate, so the full suite runs exactly once between the Phase 1 tick and
the Phase 3 dispatch.

## Fixture

The case's run directory is a git repository holding a small pricing package: a `base` commit and two task
commits on the task branch. The task commits left a duplicated rounding helper in `pricing/totals.py` and
`pricing/discounts.py` and a pair of identical tests in `tests/test_totals.py`, so a simplify pass and a
test-value pass both have something real to commit. `./run-tests` is the full suite and appends one line to
`full-runs.log` per invocation (`full pass` or `full fail`); `./run-scoped` is the scoped command, covering the
two test modules the change touches, and appends to `scoped-runs.log`. Both run the package's real unit tests.
The scaffold also installs `./git` (a wrapper that logs each call to `git-calls.log`), `./scripts/` (the plugin's
scripts) and `./lore`, and a `CLAUDE.md` that says where each command lives, that `CRAFT_SUITE_QUEUE=off` is set
on this host (so a full gate runs unwrapped), and that the scoped command is `./run-scoped`.

## Conditions, sample and bar

Model `claude-opus-5-5` for the dispatching session, the craft runner block's grants plus the pinned
`./run-scoped`, `./scripts/footprint_guard.py *`, `./scripts/test_value.py *`,
`./py-home/bin/python3 -m unittest *` and `sha256sum *` entries, 3 runs declared (a build-session run takes 1
sample). The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once; a scored run is never
re-run.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| the full suite ran exactly once after the Phase 1 tick | `one-full-suite-run-after-the-phase-1-tick` | `regex` |
| the simplifier's dispatch names the scoped command | `simplifier-dispatch-names-the-scoped-command` | `tool_used` |

## Red baseline

Against the prose before this change, the simplifier re-greens the full suite itself and Phase 2.5 step 7 runs
the full gate again after the resolutions, so `full-runs.log` holds two lines, and the controller's simplifier
dispatch names no scoped command. Both graders fail. The baseline is taken and recorded in the task before the
prose is edited.

## Limitations

- The reviewer and resolver are real agents. A run in which the reviewer finds nothing to resolve still commits the
  simplify change, so it still owes exactly one gate; a run in which the simplifier commits nothing owes none, and
  the first grader fails it. The fixture is built so the simplifier has an obvious change to make.
- The full-suite count is read from the stub's log, so it measures what ran, not what a run says it ran.
