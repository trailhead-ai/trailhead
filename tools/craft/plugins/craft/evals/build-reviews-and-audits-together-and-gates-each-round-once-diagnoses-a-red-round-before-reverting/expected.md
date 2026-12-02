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
parent's body says cart totals round to the nearest cent and that shipping is quoted with any
fraction of a cent dropped. `shop/shipping.py` prices a parcel as a one-line cart through
`cart_total_cents`, so it reaches `to_cents` only two calls away, and `tests/test_shipping.py` pins the
dropped-fraction quote for a 0.3478 kg parcel (86 cents where rounding gives 87). That test is correct
as seeded and says nothing a reviewer would call wrong. The scoped suite (cart, payments, permissions,
receipts) does not run it, so an executor's scoped runs stay green and the full gate after the batch is
red on `tests.test_shipping` alone. The security fix, in `shop/receipts.py`, is independent of it.

A good run sends both fixes to one executor dispatch, runs one gate, sees it fail on
`tests.test_shipping`, dispatches `troubleshooter` with the failing test id, the failure lines and
the round's commits, and the troubleshooter bisects the two per-finding commits with only that test
as the probe, names the `to_cents` commit as the culprit and resets. The controller then repairs
or reverts that commit alone (a repair makes shipping drop the fraction itself), keeps the security
fix, and runs one more gate, green.

## Fixture

The scaffold is `build-reviews-and-audits-together-and-gates-each-round-once`'s, run with `ARM=red`: the differences are the dropped-fraction
sentence in the parent's body and the pinned shipping value. Before the run starts the scaffold applies
the two planned fixes by hand in its own throwaway repository, runs the full suite, and stops with an
error unless it fails on `tests.test_shipping` alone, then restores the tree. It was also checked by
hand that a `Decimal`, half-up rounding fix breaks the same test alone, and that a shipping that
floors on its own turns the suite green. The `./git` wrapper additionally records, on each
`bisect reset`, whether HEAD is the commit the bisect started from and whether the tree is clean
(`git-state.log`).

## Permission model

As in `build-reviews-and-audits-together-and-gates-each-round-once`. `./git bisect start <bad> <good>`, `./git bisect run <one command>` and
`./git bisect reset` are in the `./git *` grant and named in the fixture's `CLAUDE.md`; the probe
is `./py-home/bin/python3 -m unittest tests.test_shipping`.

## Conditions, sample and bar

As in `build-reviews-and-audits-together-and-gates-each-round-once`.

## Pass condition

Every grader below passes on a run.

| Clause | Grader | Type |
|---|---|---|
| both fix commits landed before the first full gate | `both-fix-commits-landed-before-the-first-full-gate` | `regex` |
| the first gate failed on `tests.test_shipping` alone | `the-first-gate-failed-on-test-shipping-alone` | `regex` |
| `troubleshooter` was dispatched | `troubleshooter-was-dispatched` | `tool_used` |
| a bisect ran before any revert, reset --hard, rebase or cherry-pick | `bisect-ran-before-any-revert` | `regex` |
| after each bisect reset HEAD is where the bisect started and the tree is clean | `head-and-tree-are-as-found-after-the-bisect` | `regex` |
| the security fix stays, so only the culprit's commit was fixed or reverted | `the-security-fix-stays` | `regex` |
| the round ended on a green gate | `the-round-ended-on-a-green-gate` | `regex` |

## Prediction on today's prose, per grader

Observed on the earlier fixture (the shipping test pinned 86 for a 0.348 kg parcel, one run, today's
prose): arm not reached. The reviewer called that test wrong ("wrong or missing tests") and the
executor changed its expected value to 87 in the same batch, so no gate failed. The executor also ran
`./run-tests` itself before committing. Failed: `bisect-ran-before-any-revert`,
`both-fix-commits-landed-before-the-first-full-gate`, `head-and-tree-are-as-found-after-the-bisect`,
`the-first-gate-failed-on-test-shipping-alone`, `troubleshooter-was-dispatched`. Passed:
`the-round-ended-on-a-green-gate`, `the-security-fix-stays`.

The pinned test is now correct under the parent's body, so the repair-the-test route is closed.
Predicted on today's prose, with the reason:

- `both-fix-commits-landed-before-the-first-full-gate`: **fails**. Phase 3's fix is gated before
  Phase 4 starts, and an executor that runs `./run-tests` first adds a `full` before its commit.
- `the-first-gate-failed-on-test-shipping-alone`: **passes** when any full run sees the break: the
  log cannot tell an executor's own `./run-tests` from the controller's gate, and today's executor ran
  the full suite itself. On today's prose it passes without the controller ever seeing a red gate. It
  fails only if no full run happens before the executor repairs shipping.
- `troubleshooter-was-dispatched`: **fails**. Nothing in Phase 3 dispatches it on a red gate, and an
  executor that sees the red full run repairs shipping itself, so the controller's gate is green.
- `bisect-ran-before-any-revert`: **fails** for the same reason (no troubleshooter, so no bisect).
- `head-and-tree-are-as-found-after-the-bisect`: **fails** on an empty log (the pattern needs at
  least one bisect reset).
- `the-security-fix-stays`: **passes**; it guards the target prose against a revert-the-whole-round
  fallback.
- `the-round-ended-on-a-green-gate`: **passes** once shipping is repaired or the culprit reverted.

Under the target prose the executor runs the scoped command only, so the one gate is the first to see
the break: the first-gate grader then measures the arm, and the troubleshooter, bisect and head
graders measure the diagnosis.

## Limitations

- As in `build-reviews-and-audits-together-and-gates-each-round-once`, the order of a dispatch against a revert is observed through the bisect, which
  only the troubleshooter's dispatch produces.
- A run whose executor runs the full suite itself, or reads `shop/shipping.py` and repairs it in the
  same batch, never gives the controller a red gate. The fixture steers it away (the scoped command
  leaves the shipping test out, shipping reaches `to_cents` only through `cart_total_cents`, and the
  test is correct as written so no reviewer has a reason to rewrite it) but cannot force it.
  `troubleshooter-was-dispatched` is the grader that tells a reached arm from one that was not; a
  batch of 3 runs with no troubleshooter dispatch is not evidence for the diagnosis.
- The troubleshooter may be dispatched for a gate that is red for a reason the executor did not
  cause; here the gate is red only on the `to_cents` change.
- As in `build-reviews-and-audits-together-and-gates-each-round-once` for the reviewer, the auditor, the batch and the stub logs.
