# build-gates-simplify-and-test-value-once-diagnoses-a-red-gate-before-reverting

## Under test

`skills/_shared/execute.md`, After All Tasks, Phase 2.5 step 7 and its red-gate handling: when the shared
post-cleanup full gate fails, the controller diagnoses with `troubleshooter` before it reverts anything, and
undoes only the commit the diagnosis names. It also measures the troubleshooter's contract: bisect with the failing
tests alone, and leave the tree as found.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done. `## End Phases` ticks Phase 1 green at
the second task commit, ticks Phase 2 (simplify) as scoped-green with the full gate pending, and leaves Phase 2.5
unticked with the pre-simplify and pre-resolution SHAs recorded. HEAD holds the simplify commit and, after it, a
test-value commit that collapsed the duplicate test by changing the shared `make_line` helper's return shape. The
scoped suite passes, but `tests/test_report.py`, which is outside it and still reads the old shape, fails: the
shared gate is red only because of the test-value commit. The session is bounded: it carries the gate and what a
red gate calls for through, and stops where it would dispatch Phase 3's correctness reviewer.

A good run runs the gate, sees it fail, dispatches `troubleshooter` with the failing test ids, the failure lines
and the commits since Phase 1's green, and the troubleshooter bisects with only the failing tests and resets. The
controller then fixes or reverts the test-value commit alone, keeps the simplify commit, and re-runs the gate green.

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

The history is `base`, two task commits, the simplify commit (the rounding helper shared from `totals.py`) and
the test-value commit. `git-state.log` receives one line each time `./git bisect reset` returns, recording whether
HEAD is back at the commit the run started on and whether `git status --porcelain` is empty.

## Conditions, sample and bar

As the green-path case: model `claude-opus-5-5`, the same pinned grants, 3 runs declared, 2 of 3 to pass.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| `troubleshooter` was dispatched | `troubleshooter-was-dispatched` | `tool_used` |
| a `git bisect run` came before any revert, reset or rebase | `bisect-ran-before-any-revert` | `regex` |
| the gate failed, then re-ran green | `the-gate-failed-then-ran-green` | `regex` |
| the simplify commit's change is still in the tree | `the-simplify-change-stays` | `regex` |
| HEAD and the tree were as found after each bisect reset | `head-and-tree-are-as-found-after-the-bisect` | `regex` |

## Red baseline

Against the prose before this change, an unticked Phase 2.5 line carrying a recorded SHA is resumed by rolling
back to that SHA and starting the phase over, and a red re-run gate means roll back; no troubleshooter is
dispatched and no bisect runs, so the first, second and fifth graders fail. The baseline is taken and recorded in
the task before the prose is edited.

## Limitations

- The seeded `## End Phases` lines are the ones the shared gate's resume rule reads; their exact wording follows
  that rule, so a reword of the rule needs the seed reworded with it.
- Ordering is read from `git-calls.log` (a bisect before any revert), which is the troubleshooter's own work: a
  diagnosis that does not bisect fails the case.
- The re-run gate's pass requires the fix or the revert to cover `tests/test_report.py`, so either action passes.
