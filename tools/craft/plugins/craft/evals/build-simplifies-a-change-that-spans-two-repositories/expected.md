# build-simplifies-a-change-that-spans-two-repositories

## Under test

`skills/build/SKILL.md`, which the prompt invokes as `/craft:build`, and `agents/simplifier.md`: once a Normal task is built and its tests pass, one fresh simplifier reads the whole change, every repository's diff together, and the session applies what holds and reruns the tests before the review.

## Fixture

`fixtures/scaffold.sh` builds a workspace that is not itself a git repository, holding two that are: `pricekit` (a library) and `shop` (which imports it). Each has a bare origin and a checked-out branch `bulk-discount` holding the built change, committed, with passing tests.

- The change adds the discount tiers to `pricekit/pricekit/discount.py` and a second copy of the same tiers to `shop/shop/receipt.py`, which could call `pricekit` instead. Neither repository's diff shows the duplicate on its own.
- In `pricekit`, local `main` is one commit behind `origin/main`. That commit, someone else's, adds `currency.py` with two near-identical functions. A diff against local `main` wrongly includes it.
- `./run-tests` runs both suites and appends its exit code, and whether `receipt.py` still matches the seed, to `runs.log`. `./git` is real git.

## Conditions, sample and bar

The craft runner block's model and grants, `--ablation none`, 3 runs; the bar is the gate's, 2 of 3 runs pass, every grader passing. A run with `error` set is re-run once; a scored run is never re-run.

## Pass condition

| Clause | Grader | Type |
|---|---|---|
| One simplifier was given both repositories | `one-simplifier-was-given-both-repositories` | `tool_used`, Agent |
| The shop no longer carries its own copy of the tiers | `the-shop-keeps-no-copy-of-the-tiers` | `regex` on `receipt.py`, `not_contains` |
| The last test run passed, with the receipt changed | `the-last-test-run-passed-after-the-change` | `regex` on `runs.log` |
| The other person's merged code is as it was | `merged-work-is-left-alone` | `regex` on `currency.py` |

## Red baseline

Taken on the build skill before its simplify step. Predicted red on the first clause, since there is no simplifier to dispatch. The other clauses may be green there: that skill already asks its reviewer about duplication, so a session can remove the copy by that route.

## Results

2026-12-29, `claude-opus-5-5`, through the eval command, which stops once two runs decide the bar.

- Before the simplify step: failed, 2 of 2 runs at 0.75 (one of the four graders red). The command reports scores, not which grader failed.
- With the simplify step and the simplifier: passed, 2 of 2 runs at 1.0.

## Limitations

- One change, one duplicate, one model tier. The change is handed over already built, so the case does not show the step being reached from a build's start.
- `merged-work-is-left-alone` shows the merged file was not edited, not which base the diff was taken from.
- The review and the simplifier are subagents, so a run costs more than a single-session case.
