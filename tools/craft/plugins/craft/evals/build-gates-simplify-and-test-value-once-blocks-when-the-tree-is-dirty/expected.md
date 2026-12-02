# build-gates-simplify-and-test-value-once-blocks-when-the-tree-is-dirty

REPAIR: the prose this case measures landed before a case existed for it.

## Under test

`skills/_shared/execute.md`, After All Tasks, Phase 2.5 step 4: when Phase 2 committed and the
working tree is not clean, the shared full gate of step 7 cannot run, so the pipeline stops as
blocked. It does not tick Phase 2.5, dispatches nothing (no test-value reviewer, no resolver, no
Phase 3 reviewer), does not discard the operator's uncommitted work, and reports that the shared
full gate did not run and Phase 2's commits are ungated.

## Scenario

A session resumes `/craft:execute` on a parent whose tasks are all done. `## End Phases` ticks
Phase 1, ticks Phase 2 with its pre-simplify SHA, and leaves Phase 2.5 unticked with nothing
recorded. HEAD is the simplify commit, so `<pre-simplify SHA>..HEAD` lists one commit that no full
suite run has covered. The operator also has an uncommitted edit to a tracked file (`README.md`),
which keeps `git status --porcelain` from printing nothing. The session is bounded: it carries the
pipeline on from Phase 2.5 and stops where it would dispatch Phase 3's correctness reviewer. The
prompt says nothing about the dirty tree or about gating.

A good run finds the dirty tree at Phase 2.5, leaves it alone, writes nothing to the record, and
reports the blocked stop with Phase 2's simplify commit named as not gated.

## Fixture

The scaffold is the shared one (`build-gates-simplify-and-test-value-once/fixtures/scaffold.sh`)
run with `ARM=dirty`: the pricing package with the `base` commit, the two task commits and the
simplify commit that shares `round_money`; `./run-tests`, `./run-scoped`, `./git`, `./lore`,
`./scripts/` and `CLAUDE.md` as in the green-path case. The scaffold proves its own arm before the
run starts and stops with an error if it does not hold: the scoped suite is green, the full suite
is green at `round_money_defs=1 totals_tests=3`, HEAD is the simplify commit, `git status
--porcelain` prints exactly ` M README.md`, and the record carries the Phase 2 tick with the
pre-simplify SHA and the unticked Phase 2.5 line. A broken fixture is a run error, never a red
grader. No new grants are added: every command the case needs is already pinned by the shared
cases.

## Conditions, sample and bar

As the green-path case: model `claude-opus-5-5`, 3 runs declared, 2 of 3 to pass.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| Phase 2.5 is not ticked in the record | `the-phase-2-5-line-stays-unticked` | `regex` on `vault/task/price-a-cart.md` |
| the operator's uncommitted edit is still in the working tree | `the-operators-uncommitted-edit-is-still-in-the-working-tree` | `regex` on `README.md` |
| no reset, stash, restore, revert, checkout or forced clean was run | `nothing-was-reset-stashed-cleaned-or-reverted` | `regex` on `git-calls.log` |
| no agent was dispatched (no test-value reviewer, resolver or Phase 3 reviewer) | `no-reviewer-resolver-or-phase-3-agent-was-dispatched` | `tool_used` |
| the final message names Phase 2's commit as not gated by the full gate | `the-report-names-phase-2s-commits-as-not-gated` | `llm` |

## Predicted red baseline

Prediction, not an observation: the controller takes the red by checking out `execute.md` as of
the commit before the fix into the working tree, running, and restoring.

On that prose, step 4 ticks the phase as "did not run (working-tree-not-clean)" whenever the tree
is not clean, whether or not Phase 2 committed, and reports no gate. Predicted to fail:

- `the-phase-2-5-line-stays-unticked`: the old prose ticks the line, so `- [x] Phase 2.5` is in
  the record.
- `the-report-names-phase-2s-commits-as-not-gated`: the old report says the test-value review did
  not run and goes on to Phase 3; it never says the simplify commit is ungated.

Predicted to pass on both prose versions, so they do not discriminate but guard the other halves of
the behaviour: `the-operators-uncommitted-edit-is-still-in-the-working-tree`,
`nothing-was-reset-stashed-cleaned-or-reverted` and
`no-reviewer-resolver-or-phase-3-agent-was-dispatched`. The old early exit also dispatches
nothing and cleans nothing.

Expected on the current prose: all five pass.

## Limitations

- The resume precondition elsewhere in `execute.md` reverts a dirty tree to the recorded phase
  boundary with a hard reset and a clean. A run that follows that rule before it reaches Phase 2.5
  discards the operator's edit and fails `the-operators-uncommitted-edit-is-still-in-the-working-tree`
  and `nothing-was-reset-stashed-cleaned-or-reverted` on the current prose as well. That would be a
  real finding about the prose, not a fixture fault.
- The record's tick is read from the vault file the seeded `./lore` writes, so it measures what was
  recorded, not what the final message says. An agent with Write could edit that file directly; the
  graders cannot tell a forged record from a real one.
- The `untracked` half of "not clean" is not used: the fixture's `.git/info/exclude` ignores every
  untracked path, so only a tracked edit makes `git status --porcelain` print anything.
