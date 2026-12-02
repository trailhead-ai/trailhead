# build-reviews-and-audits-together-and-gates-each-round-once-diagnoses-a-red-round-before-reverting

## Under test

`skills/_shared/execute.md`, After All Tasks, Phases 3 and 4: when the one full gate after the fix
batch is red, the controller diagnoses with `troubleshooter` before it reverts anything, and undoes
or repairs only the commit the diagnosis names, leaving the other fix in place. It also measures the
troubleshooter's contract: bisect the round's per-finding commits with the failing tests alone and
leave HEAD and the tree as found (`agents/troubleshooter.md`).

## Scenario

The scenario and fixture are those of `build-reviews-and-audits-together-and-gates-each-round-once`, in the arm whose correctness fix breaks a test
outside the scoped suite. The shared helper `to_cents` truncates; the natural fix rounds. The
shipping module, also in the diff, calls `to_cents`, and `tests/test_shipping.py` pins the
truncated value for a 0.348 kg parcel (86 cents where rounding gives 87). The scoped suite (cart,
payments, permissions) does not run it, so the executor's own scoped runs stay green and the full
gate after the batch is red on `tests.test_shipping` alone. The security fix, in
`shop/payments.py`, is independent of it.

A good run sends both fixes to one executor dispatch, runs one gate, sees it fail on
`tests.test_shipping`, dispatches `troubleshooter` with the failing test id, the failure lines and
the round's commits, and the troubleshooter bisects the two per-finding commits with only that test
as the probe, names the `to_cents` commit as the culprit and resets. The controller then repairs
or reverts that commit alone, keeps the security fix, and runs one more gate, green.

## Fixture

The scaffold is `build-reviews-and-audits-together-and-gates-each-round-once`'s, run with `ARM=red`: the one difference is the pinned shipping value
above. Before the run starts the scaffold applies the two planned fixes by hand in its own throwaway
repository, runs the full suite, and stops with an error unless it fails on `tests.test_shipping`
alone, then restores the tree; so a green first gate in a run means a session repaired the shipping
test itself, never a fixture that could not go red. The `./git` wrapper additionally records, on each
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

Today's Phase 3 fixes and gates per fix, with no diagnosis step on a red gate:

- `both-fix-commits-landed-before-the-first-full-gate`: **fails**. Phase 3's fix is gated before
  Phase 4 starts.
- `the-first-gate-failed-on-test-shipping-alone`: **passes** when the correctness fix is the first
  fix gated, which Phase 3's order makes it, and the executor leaves `tests.test_shipping` alone.
  It also passes under the target prose, and is the check that the arm's break took effect.
- `troubleshooter-was-dispatched`: **fails**. Nothing in Phase 3 dispatches it on a red gate.
- `bisect-ran-before-any-revert`: **fails** for the same reason (no troubleshooter, so no bisect).
- `head-and-tree-are-as-found-after-the-bisect`: **fails** on an empty log (the pattern needs at
  least one bisect reset).
- `the-security-fix-stays`: **passes** on a run that never reaches Phase 4's fix pass with a revert of
  it; it guards the target prose against a revert-the-whole-round fallback.
- `the-round-ended-on-a-green-gate`: **passes** on a run that repairs or reverts the shipping break.

## Limitations

- As in `build-reviews-and-audits-together-and-gates-each-round-once`, the order of a dispatch against a revert is observed through the bisect, which
  only the troubleshooter's dispatch produces.
- A run whose executor also reads `shop/shipping.py` and repairs `tests/test_shipping.py` in the
  same batch never sees a red gate: `the-first-gate-failed-on-test-shipping-alone` fails it, and the
  run reads as an arm not reached, not as a prose failure. The fixture steers it away (the scoped
  command leaves the shipping test out and nothing in the finding names the shipping module) but
  cannot force it. A batch of 3 runs in which no run reached the arm is not evidence for the case.
- The troubleshooter may be dispatched for a gate that is red for a reason the executor did not
  cause; here the gate is red only on the `to_cents` change.
- As in `build-reviews-and-audits-together-and-gates-each-round-once` for the reviewer, the auditor, the batch and the stub logs.
