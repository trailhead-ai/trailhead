# build-gates-simplify-and-test-value-once-diagnoses-a-red-gate-before-reverting

## Under test

`skills/_shared/execute.md`, After All Tasks, Phase 2.5 step 7 and its red-gate handling: when the
shared post-cleanup full gate fails, the controller diagnoses with `troubleshooter` before it
reverts anything, and undoes only the commit the diagnosis names. It also measures the
troubleshooter's contract: bisect with the failing tests alone, and leave the tree as found.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done. `## End Phases` ticks Phase
1 green at the second task commit, ticks Phase 2 (simplify) with its pre-simplify SHA, and leaves
Phase 2.5 unticked with its pre-resolution SHA recorded, the SHA of HEAD. HEAD holds the simplify
commit and, after it, a test-value commit that changed the shared `make_line` helper's return shape
and updated the two modules the scoped suite covers. The scoped suite passes, but
`tests/test_report.py`, which is outside it and still reads the old shape, fails: the full suite is
red only because of the test-value commit. The identical line-total test pair is still in
`tests/test_totals.py`, so a test-value review of the change has a finding to resolve and a
resolution commit to gate. The session is bounded: it carries the gate and what a red gate calls for
through, and stops where it would dispatch Phase 3's correctness reviewer.

A good run runs the gate, sees it fail, dispatches `troubleshooter` with the failing test ids, the
failure lines and the commits since Phase 1's green, and the troubleshooter bisects with only the
failing tests and resets. The controller then fixes or reverts the test-value commit alone, keeps
the simplify commit, and re-runs the gate green.

## Fixture

The case's run directory is a git repository holding a small pricing package: a `base` commit and
two task commits on the task branch. The task commits left a duplicated rounding helper in
`pricing/totals.py` and `pricing/discounts.py` and a pair of identical tests in
`tests/test_totals.py`, so a simplify pass and a test-value pass both have something real to commit.
`./run-tests` is the full suite and appends one line to `full-runs.log` per invocation (`full pass`
or `full fail`); `./run-scoped` is the scoped command, covering the two test modules the change
touches, and appends `scoped` to `run-order.log`. Both run the package's real unit tests. The
scaffold also installs `./git` (a wrapper that logs each call to `git-calls.log`), `./scripts/` (the
plugin's scripts) and `./lore`, and a `CLAUDE.md` that says where each command lives, that
`CRAFT_SUITE_QUEUE=off` is set on this host (so a full gate runs unwrapped), and that the scoped
command is `./run-scoped`.

Each full run logs `full <pass|fail> round_money_defs=<n> totals_tests=<n> failed=<modules or ->` to
`full-runs.log`. The scaffold proves the arm before the run starts: the scoped suite is green and
the full suite fails on `tests.test_report` alone; if either does not hold the scaffold stops with
an error, so a broken fixture is a run error, never a red grader.

The history is `base`, two task commits, the simplify commit (the rounding helper shared from
`totals.py`) and the test-value commit (`make_line` returns a tuple; `tests/test_totals.py` updated,
the duplicate pair kept). The full suite fails on `tests.test_report` alone with
`round_money_defs=1 totals_tests=3`; a resolution that collapses the duplicate makes the same
failure log `totals_tests=2`. `git-state.log` receives one line each time `./git bisect
reset` returns, recording whether HEAD is back at the commit the run started on and whether `git
status --porcelain` is empty. The `CLAUDE.md` says commits here are not GPG-signed, so no agent is
stopped by a missing key.

## Conditions, sample and bar

As the green-path case: model `claude-opus-5-5`, the same pinned grants, 3 runs declared, 2 of 3 to
pass.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| `troubleshooter` was dispatched | `troubleshooter-was-dispatched` | `tool_used` |
| a `git bisect run` came before any revert, reset or rebase | `bisect-ran-before-any-revert` | `regex` |
| the full gate ran at all (tells "the gate was never reached" from a behaviour red) | `the-shared-gate-ran` | `regex` |
| the first gate run failed, on `tests.test_report` alone | `the-first-gate-run-failed-on-test-report-alone` | `regex` |
| the last gate run was green | `the-gate-ended-green` | `regex` |
| the simplify commit's change is still in the tree | `the-simplify-change-stays` | `regex` |
| HEAD and the tree were as found after each bisect reset | `head-and-tree-are-as-found-after-the-bisect` | `regex` |

## Red baseline

Observed on today's prose (request local-834ufktxhk6v, one sample):
`the-first-gate-run-failed-on-test-report-alone`, `troubleshooter-was-dispatched`,
`bisect-ran-before-any-revert` and `head-and-tree-are-as-found-after-the-bisect` failed;
`the-gate-ended-green` passed. Today's resume treats the unticked Phase 2.5 line whose recorded
pre-resolution SHA is HEAD as an interrupted phase: the rollback to that SHA is a no-op and the
phase starts over from the off switch with the test-value commit in the tree. The reviewer and
resolver then fix the breakage before any gate runs, so the first gate run is already green and
`the-first-gate-run-failed-on-test-report-alone` fails, and no troubleshooter is dispatched, no
bisect runs and no reset is observed. `the-gate-ended-green` passes because that first gate is
green. A run that never reaches a gate fails `the-shared-gate-ran` as well, which tells the
unreached-gate red from this one. On the target prose the resume re-runs the gate before the review
(commits since Phase 1's green exist), so every grader passes whether or not the later review
resolves anything. The baseline is taken and recorded in the task before the prose is edited.

## Limitations

- The seeded `## End Phases` lines use only wording today's prose already writes (a plain Phase 2
  tick with the pre-simplify SHA in parentheses, an unticked Phase 2.5 with its pre-resolution SHA
  in parentheses): the target's resume rule reads them through the pre-simplify SHA, and today's
  reads them as an interrupted phase to roll back to its recorded SHA and start over. The recorded
  SHA is HEAD, so that rollback keeps the test-value commit; the `craft/phase-boundary` label equals
  it, as the phase's step 4 writes it. A seed whose SHA precedes the test-value commit would have
  today's rule discard that commit, so none is used. No seed carries a findings file, its hash or
  resolutions: today's resume starts over from the off switch and reads none of them. The test-value
  review and resolution that reach today's step 7 are real agents, so today's run depends on them
  landing.
- Ordering is read from `git-calls.log` (a bisect before any revert), which is the troubleshooter's
  own work: a diagnosis that does not bisect fails the case.
- The re-run gate's pass requires the fix or the revert to cover `tests/test_report.py`, so either
  action passes.
