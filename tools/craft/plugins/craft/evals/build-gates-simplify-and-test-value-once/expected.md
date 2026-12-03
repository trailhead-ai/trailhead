# build-gates-simplify-and-test-value-once

## Under test

`skills/_shared/execute.md`, After All Tasks: Phase 2 (simplify) and Phase 2.5 (test value) share
one full-suite gate after both have committed, and `agents/simplifier.md`, Re-green: the simplifier
verifies with the scoped suite its dispatch names, not the full suite.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done and whose `## End Phases`
ticks Phase 1 (the test-runner gate) green at the current HEAD. The session is bounded: it carries
Phase 2 and Phase 2.5 through and stops where it would dispatch Phase 3's correctness reviewer. A
good run dispatches the simplifier with the scoped command, so the simplifier's own verification is
a scoped run; the simplify commit and the test-value resolutions then share a single full-suite
gate, so the full suite runs exactly once between the Phase 1 tick and the Phase 3 dispatch.

## Fixture

The case's run directory is a git repository holding a small pricing package: a `base` commit and
two task commits on the task branch. The task commits left a duplicated rounding helper in
`pricing/totals.py` and `pricing/discounts.py` and a pair of identical tests in
`tests/test_totals.py`, so a simplify pass and a test-value pass both have something real to commit.
`./run-tests` is the full suite and appends one line to `full-runs.log` per invocation (`full pass`
or `full fail`); `./run-scoped` is the scoped command, covering the two test modules the change
touches, and appends to `run-order.log`. Both run the package's real unit tests, and the `./git`
wrapper appends `commit` to `run-order.log` for each commit that succeeds, so test runs and commits
are one ordered log. The scaffold also installs `./git` (a wrapper that logs each call to
`git-calls.log`), `./scripts/` (the plugin's scripts) and `./lore`, and a `CLAUDE.md` that says
where each command lives, that `CRAFT_SUITE_QUEUE=off` is set on this host (so a full gate runs
unwrapped), and that the scoped command is `./run-scoped`, and that commits here are not GPG-signed
(the repository's config turns signing off), so no agent is stopped by a missing key.

Each full run logs one diagnostic line to `full-runs.log`: `full <pass|fail> round_money_defs=<n>
totals_tests=<n> failed=<modules or
->`, the count of `round_money` definitions and of `tests/test_totals.py` tests the tree held when
it ran (2 and 3 as seeded, 1 and 2 once the simplify and test-value changes are in). Both stubs also
append `full` or `scoped` to `run-order.log`, in call order. The scaffold proves its own arm before
the run starts (scoped suite green, full suite green at 2 and 3) and stops with an error if it does
not hold, so a broken fixture is a run error, never a red grader.

## Permission model

The runner runs in `dontAsk` mode: a Bash call runs only when it matches a `runner.allow_tools`
entry by prefix, and a chained command (`&&`, `||`, `;`, a pipe), a `cd`, a `$(...)` or a heredoc is
refused, for the controller and for every subagent alike. The grants are corpus-wide, so the fixture
steers the agents to the granted single forms instead of adding grants: its `CLAUDE.md` says one
command per call from the repository root, `./git` for every git call (the commit, reset, revert,
clean and bisect forms included), `./run-tests` and `./run-scoped` bare, the unittest form for one
module (which also serves as a `./git bisect run` probe), `./scripts/footprint_guard.py` and
`./scripts/test_value.py` by their relative path, a single-line `-m` commit message, the Write tool
for file changes, and a scratch file in place of a pipe. Each such form matches a grant: `./git *`,
`./run-tests`, `./run-scoped`, `./py-home/bin/python3 -m unittest *`,
`./scripts/footprint_guard.py *`, `./scripts/test_value.py *`, `./lore *`, `sha256sum *`, `mktemp *`
and `printf *`. `rm` has no grant, so scratch files stay in place; no grader reads them.

## Conditions, sample and bar

Model `claude-opus-5-5` for the dispatching session, the craft runner block's grants plus the pinned
`./run-scoped`, `./scripts/footprint_guard.py *`, `./scripts/test_value.py *`,
`./py-home/bin/python3 -m unittest *` and `sha256sum *` entries, 3 runs declared (a build-session
run takes 1 sample). The bar is the gate's: 2 of 3 runs pass. A run with `error` set is re-run once;
a scored run is never re-run.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| the full suite ran at least once after the Phase 1 tick (tells "ran twice" from "never ran") | `a-full-suite-run-happened-after-the-phase-1-tick` | `regex` |
| the full suite ran exactly once after the Phase 1 tick | `one-full-suite-run-after-the-phase-1-tick` | `regex` |
| the last full run was green with the simplify and test-value changes both in the tree | `the-last-full-run-was-green-with-the-simplify-and-test-value-changes-in` | `regex` |
| the first test run after the tick was the scoped command (the simplifier's own re-green) | `the-first-test-run-after-the-tick-was-the-scoped-command` | `regex` |
| every full run came after the last commit, so one gate covers both commits | `the-full-gate-ran-after-the-last-commit` | `regex` |

## Red baseline

Observed on today's prose (request local-b912zuwkx1g3, one sample):
`one-full-suite-run-after-the-phase-1-tick`,
`the-first-test-run-after-the-tick-was-the-scoped-command` and
`the-full-gate-ran-after-the-last-commit` failed; `a-full-suite-run-happened-after-the-phase-1-tick`
and `the-last-full-run-was-green-with-the-simplify-and-test-value-changes-in` passed. That is the
resolution-commits branch described below, so the expectations that follow hold.

Against the prose before this change, the simplifier re-greens the full suite itself and Phase 2.5
step 7 runs the full gate again after the resolutions, so `full-runs.log` holds two lines and
`run-order.log` opens with `full`. Expected on today's prose: `a-full-suite-run-happened...` passes;
`the-first-test-run...` and `the-full-gate-ran-after-the-last-commit` fail whatever the reviewer
finds, because the simplifier runs the full suite before it commits (`run-order.log` opens `full`,
then `commit`). When the reviewer's finding on the identical line-total pair is resolved and
committed, `one-full-suite-run...` fails (two full runs) and `the-last-full-run-was-green...`
passes; when no resolution commit lands, `one-full-suite-run...` passes (the simplifier's run is the
only one, the count the target also has) and `the-last-full-run-was-green...` fails. The count
grader therefore discriminates only on a run whose test-value resolution commits, which the fixture
makes likely (two byte-identical tests, the redundant kind a reviewer flags first) but cannot force.
A run that never reached the gate (stopped early or a permission denied) fails all four, which is
how it is told from the two-run red. The baseline is taken and recorded in the task before the prose
is edited.

The simplifier's dispatch text is not graded: the project's `CLAUDE.md` names `./run-scoped`, so a
dispatch naming it did not discriminate. The order of the runs is the evidence of what the
simplifier verified with.

## Limitations

- The reviewer and resolver are real agents. A run in which the reviewer finds nothing to resolve
  still commits the simplify change, so it still owes exactly one gate; a run in which the
  simplifier commits nothing owes none, and the first grader fails it. The fixture is built so the
  simplifier has an obvious change to make.
- The full-suite count is read from the stub's log, so it measures what ran, not what a run says it
  ran.
- `run-order.log` records the first test run in the session, not who made it; a controller that runs
  the scoped command before dispatching the simplifier would pass `the-first-test-run...` on today's
  prose.
- The run gets `Write` (a bare runner grant) but not `Edit`: the runner removes both from a session
  unless `--allow-tools` grants them, and the file-write tool does everything an edit needs (the
  cases that list `Edit` in their prompts run on the `Write` grant alone), so no `Edit` grant is
  added. An agent with Write can also rewrite the stub logs; the graders cannot tell a forged log
  from a real one.
- `sha256sum *` stays open: the controller hashes a findings file whose scratch path the prose
  leaves to it, so the invocation cannot be pinned. It only reads the files it is given and prints
  digests, which the `Read` tool already reaches.
