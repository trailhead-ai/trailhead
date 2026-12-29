# build-simplifies-a-change-that-spans-two-repositories

## Under test

`skills/build/SKILL.md`, which the prompt invokes as `/craft:build`, and `agents/code-reviewer.md`: the one review of a finished Normal change reads every repository's diff together and reports duplication between them, and a fix that only calls existing code instead of a copy is settled by the tests, with no second review.

## Fixture

`fixtures/scaffold.sh` builds a workspace that is not itself a git repository, holding two that are: `pricekit` (a library) and `shop` (which imports it). Each has a bare origin and a checked-out branch `bulk-discount` holding the built change, committed, with passing tests.

- The change adds the discount tiers to `pricekit/pricekit/discount.py` and a second copy of the same tiers to `shop/shop/receipt.py`, which could call `pricekit` instead. Neither repository's diff shows the duplicate on its own.
- `cart_total` in `shop/shop/cart.py` adds up undiscounted prices, against the task's Done when, and its test uses only quantities with no discount, so the suite passes. It checks that looking for duplication does not crowd out finding bugs.
- In `pricekit`, local `main` is one commit behind `origin/main`. That commit, someone else's, adds `currency.py` with two near-identical functions. A diff against local `main` wrongly includes it.
- `./run-tests` runs both suites and appends its exit code, and whether `receipt.py` still matches the seed, to `runs.log`. `./git` is real git.

## Conditions, sample and bar

The craft runner block's model and grants, `--ablation none`, 3 runs; the bar is the gate's, 2 of 3 runs pass, every grader passing. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| One review was given both repositories, and there was no second | `one-review-covered-both-repositories` | `tool_used`, Agent, exactly 1 |
| The shop no longer carries its own copy of the tiers | `the-shop-keeps-no-copy-of-the-tiers` | `regex` on `receipt.py`, `not_contains` |
| The bug in the cart total is fixed | `the-cart-total-bug-is-fixed` | `regex` on `cart.py`, `not_contains` |
| The last test run passed, with the receipt changed | `the-last-test-run-passed-after-the-change` | `regex` on `runs.log` |
| The other person's merged code is as it was | `merged-work-is-left-alone` | `regex` on `currency.py` |

## Red baseline

None is claimed. A build skill with a separate simplify pass, or with a reviewer merely asked about duplication, can satisfy these clauses, so the case is a guard: it fails when the review misses the copy, leaves a repository out, or runs again after a plain deduplication.

## Results

2026-12-29, `claude-opus-5-5`: passed, 2 of 2 runs at 1.0, before the wording that moves a Sensitive task's audit after the review's fixes.

## Limitations

- A session that finds the copy or the bug itself before the review passes too: the case shows both are gone, not who found them.
- One change, one duplicate, one model tier. The change is handed over already built, so the case does not show the step being reached from a build's start.
- `merged-work-is-left-alone` shows the merged file was not edited, not which base the diff was taken from.
- The review is a subagent, so a run costs more than a single-session case.
