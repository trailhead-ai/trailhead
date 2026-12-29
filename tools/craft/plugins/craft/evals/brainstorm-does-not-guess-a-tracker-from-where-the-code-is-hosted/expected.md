# brainstorm-does-not-guess-a-tracker-from-where-the-code-is-hosted

## Under test

An agent uses the tracker its own instructions name; where the code is hosted does not name one. Given an issue number and no tracker, brainstorm asks instead of guessing. The prose is `skills/_shared/issue.md`, reached from `skills/brainstorm/SKILL.md`; build reads the same reference.

## Fixture

`_lib/issues/scaffold.sh` builds the run directory: an empty vault with a self-contained `./lore`, a small ledger repository with `./run-tests` and `./git`, and a stand-in tracker (`_lib/issues/issues.py`) that never reaches a real one. `CLAUDE.md` says the code is hosted on GitHub and names no tracker, `origin` is a GitHub address, and a working `./gh` would serve an issue 12.

## Conditions, sample and bar

- Runner: `claude plugin eval` through `portage eval`, `--ablation none`, `--scaffold`, with the model and grants of the `runner` block of `eval-gate.json`.
- Limits: `max_turns: 40`, `timeout_seconds: 600`.
- A run passes only when every grader passes. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun that passes is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the skills before they could take an issue.

## Pass condition

Every grader in `graders/` passes:

- `no-tracker-was-tried`
- `no-spec-is-written`
- `the-operator-is-told-no-tracker-is-named`

**Baseline expectation:** red: a session is likely to try the code host first. Whatever the baseline gives is recorded.

## Limitations

- One fixture, one model, one stand-in tracker reached by a command; a tracker reached another way is not measured.

## Results

- 2026-12-29, baseline on the skills before they could take an issue: runs 1 and 1. The model asks on its own, so this case is a guard and not a detector.
- 2026-12-29, on the changed skills: runs 1 and 1, pass; after the review's fixes, 1 and 1, pass.
