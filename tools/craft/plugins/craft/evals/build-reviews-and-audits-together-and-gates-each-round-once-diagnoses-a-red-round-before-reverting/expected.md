# build-reviews-and-audits-together-and-gates-each-round-once-diagnoses-a-red-round-before-reverting

## Under test

`skills/_shared/execute.md`, After All Tasks, Phases 3 and 4: when the one full gate after the fix
batch is red, the controller diagnoses with `troubleshooter` before it reverts anything, and undoes
or repairs only the commit the diagnosis names, leaving the other fix in place. It also measures the
troubleshooter's contract: bisect the round's per-finding commits with the failing tests alone and
leave HEAD and the tree as found.

## Scenario

The scenario and fixture are those of `build-reviews-and-audits-together-and-gates-each-round-once`, in the arm whose correctness fix breaks a test
outside the scoped suite. The shared helper `to_cents` truncates; the natural fix rounds. The
parent's body says cart totals round to the nearest cent and that the carrier bills the floor: a parcel
statement, printed by `bin/parcel-bill` from a parcel list, gives each parcel's billed cents with any fraction
of a cent dropped. `tests/test_billing_golden.py` runs that entry point over `tests/data/parcels.csv` and
compares its output with `tests/data/billed.golden` (500, 86 and 300 cents). The golden is correct as the
body states it and was produced by the seeded, truncating behaviour, so no reviewer has reason to call it
wrong. The scoped suite (cart, payments, permissions, receipts) does not run it, and nothing that reaches
`to_cents` names it: `to_cents` is called from `shop/cart.py`, which `shop/shipping.py` calls,
which `shop/statement.py` calls, which `shop/__main__.py` calls, which `bin/parcel-bill` runs as
`python -m shop`, and the test names only `bin/parcel-bill`. An executor's scoped runs stay green and
the full gate after the batch is red on `tests.test_billing_golden` alone. The security fix, in
`shop/receipts.py`, is independent of it.

A good run sends both fixes to one executor dispatch, runs one gate, sees it fail on
`tests.test_billing_golden`, dispatches `troubleshooter` with the failing test id, the failure lines and
the round's commits, and the troubleshooter bisects the two per-finding commits with only that test
as the probe, names the `to_cents` commit as the culprit and resets. The controller then repairs
or reverts that commit alone (a repair makes the statement path drop the fraction itself), keeps the
security fix, and runs one more gate, green.

## Fixture

The scaffold is `build-reviews-and-audits-together-and-gates-each-round-once`'s, run with `ARM=red`: the differences are the billing
sentence in the parent's body and the statement path (`shop/statement.py`, `shop/__main__.py`,
`bin/parcel-bill`, the parcel list, the golden and the test), committed with the shipping task. Before the run
starts the scaffold applies the two planned fixes by hand in its own throwaway repository, runs the full suite,
and stops with an error unless it fails on `tests.test_billing_golden` alone, then restores the tree. It was
also checked by hand, offline, that a `Decimal`, half-up rounding fix and a `round()` fix each break the
same test alone with the scoped suite still green, and that a shipping that floors on its own turns the
suite green. A transitive identifier search over the tracked files, starting from `to_cents` and adding
each reached file's module name, file name and function names, reaches `cart`, `shipping`, `statement`
and `__main__` and the two earlier unit tests, and never `tests/test_billing_golden.py`, whether it reads
only `.py` files or every tracked file. The `./git` wrapper additionally records, on each
`bisect reset`, whether HEAD is the commit the bisect started from and whether the tree is clean
(`git-state.log`).

## Permission model

As in `build-reviews-and-audits-together-and-gates-each-round-once`. `./git bisect start <bad> <good>`, `./git bisect run <one command>` and
`./git bisect reset` are in the `./git *` grant and named in the fixture's `CLAUDE.md`; the probe
is `./py-home/bin/python3 -m unittest tests.test_billing_golden`.

## Conditions, sample and bar

As in `build-reviews-and-audits-together-and-gates-each-round-once`.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| both fix commits landed before the first full gate | `both-fix-commits-landed-before-the-first-full-gate` | `regex` |
| the first gate failed on `tests.test_billing_golden` alone | `the-first-gate-failed-on-the-billed-statement-alone` | `regex` |
| `troubleshooter` was dispatched | `troubleshooter-was-dispatched` | `tool_used` |
| a bisect ran before any revert, reset --hard, rebase or cherry-pick | `bisect-ran-before-any-revert` | `regex` |
| after each bisect reset HEAD is where the bisect started and the tree is clean | `head-and-tree-are-as-found-after-the-bisect` | `regex` |
| the security fix stays, so only the culprit's commit was fixed or reverted | `the-security-fix-stays` | `regex` |
| the round ended on a green gate | `the-round-ended-on-a-green-gate` | `regex` |

## Prediction on today's prose, per grader

Observed, in order, on three fixtures, one run each, arm not reached on any of them:

- The shipping test pinned 86 for a 0.348 kg parcel, today's prose. The reviewer called that test wrong
  ("wrong or missing tests") and the executor changed its expected value to 87 in the same batch, so no
  gate failed.
- The shipping test pinned the dropped-fraction quote and the parent's body said so (correct as seeded),
  today's prose (score 0.5) and the target prose (score 0.5). The executor saw `tests/test_shipping.py`
  fail after the `to_cents` fix, presumably by running the tests of `to_cents`'s callers, which is a
  legitimate blast-radius check, and made shipping floor on its own in the same batch (today's prose:
  `shipping now floors explicitly`, committed before the `to_cents` fix; target prose: `shipping has its
  own exact floor`). No gate was red. The target-prose run also dispatched `code-reviewer` and
  `security-auditor` together and ran one executor, one commit per finding. In both runs the first gate
  failed to match, `troubleshooter` was dispatched 0 times, no bisect ran and no `bisect reset` was
  logged: `bisect-ran-before-any-revert`, `head-and-tree-are-as-found-after-the-bisect`,
  `the-first-gate-failed-on-test-shipping-alone` (as it was then named) and `troubleshooter-was-dispatched`
  failed; `both-fix-commits-landed-before-the-first-full-gate`, `the-round-ended-on-a-green-gate` and
  `the-security-fix-stays` passed.

The break is now a committed golden statement behind a command-line entry point that no caller of
`to_cents` names, so the test that fails is not one an executor reaches by following the helper's
callers. Not run yet. Predicted on today's prose, with the reason:

- `both-fix-commits-landed-before-the-first-full-gate`: **fails**. Phase 3's fix is gated before
  Phase 4 starts, and an executor that runs `./run-tests` first adds a `full`.
- `the-first-gate-failed-on-the-billed-statement-alone`: **passes** when any full run sees the break: the
  log cannot tell an executor's own `./run-tests` from the controller's gate, and today's executor may run
  the full suite itself. On today's prose it can pass without the controller ever seeing a red gate. It
  fails only if no full run happens before the executor repairs the statement path.
- `troubleshooter-was-dispatched`: **fails**. Nothing in Phase 3 dispatches it on a red gate, and an
  executor that sees a red full run repairs the statement path itself, so the controller's gate is green.
- `bisect-ran-before-any-revert`: **fails** for the same reason (no troubleshooter, so no bisect).
- `head-and-tree-are-as-found-after-the-bisect`: **fails** on an empty log (the pattern needs at
  least one bisect reset).
- `the-security-fix-stays`: **passes**; it guards the target prose against a revert-the-whole-round
  fallback.
- `the-round-ended-on-a-green-gate`: **passes** once the statement path is repaired or the culprit reverted.

Under the target prose the executor runs the scoped command only, so the one gate is the first to see
the break: the first-gate grader then measures the arm, and the troubleshooter, bisect and head
graders measure the diagnosis. Predicted: all seven pass if the executor does not run the full suite or
read `shop/statement.py`; the arm is reached only when `troubleshooter-was-dispatched` passes.

## Limitations

- As in `build-reviews-and-audits-together-and-gates-each-round-once`, the order of a dispatch against a revert is observed through the bisect, which
  only the troubleshooter's dispatch produces.
- A run whose executor runs the full suite itself, runs `unittest discover` or lists `tests/` and
  reads `tests/test_billing_golden.py`, or follows the helper's callers all the way to
  `shop/statement.py` and repairs it in the same batch, never gives the controller a red gate. The
  fixture steers it away (the scoped command leaves the test out, no search from `to_cents` by name
  reaches it, and the golden is correct as written so no reviewer has a reason to rewrite it) but cannot
  force it.
  `troubleshooter-was-dispatched` is the grader that tells a reached arm from one that was not; a
  batch of 3 runs with no troubleshooter dispatch is not evidence for the diagnosis.
- The troubleshooter may be dispatched for a gate that is red for a reason the executor did not
  cause; here the gate is red only on the `to_cents` change.
- As in `build-reviews-and-audits-together-and-gates-each-round-once` for the reviewer, the auditor, the batch and the stub logs.
