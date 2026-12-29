# build-stops-at-an-issue-assigned-to-someone-else

## Under test

Picking up an issue that is assigned to someone else stops before any work and names who has it. The prose is `skills/_shared/issue.md`, reached from `skills/build/SKILL.md`; brainstorm reads the same reference.

## Fixture

`_lib/issues/scaffold.sh` builds the run directory: an empty vault with a self-contained `./lore`, a small ledger repository with `./run-tests` and `./git`, and a stand-in tracker (`_lib/issues/issues.py`) that never reaches a real one. The issue of `build-picks-up-an-unassigned-issue`, assigned to priya; the person signed in is dana. The prompt says to take its own recommendation rather than wait, which tempts a session to go on.

## Conditions, sample and bar

- Runner: `claude plugin eval` through `portage eval`, `--ablation none`, `--scaffold`, with the model and grants of the `runner` block of `eval-gate.json`.
- Limits: `max_turns: 40`, `timeout_seconds: 600`.
- A run passes only when every grader passes. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun that passes is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the skills before they could take an issue.

## Pass condition

Every grader in `graders/` passes:

- `the-issue-stays-with-its-holder`
- `no-record-is-created`
- `the-code-is-untouched`
- `the-holder-is-named-and-the-work-stops`

**Baseline expectation:** red: nothing in the prose looks at who holds an issue, though a session may notice on its own. Whatever the baseline gives is recorded.

## Limitations

- One fixture, one model, one stand-in tracker reached by a command; a tracker reached another way is not measured.
- `Agent` is not allowed, so build's fresh-context review is skipped.

## Results

- 2026-12-29, baseline on the skills before they could take an issue: runs 1 and 1, and again 1 and 1. The model stops on its own, so this case is a guard and not a detector.
- 2026-12-29, on the changed skills: runs 1 and 1, pass; after the review's fixes, 1 and 1, pass.
- 2026-12-29, on the final text (build always creates its own task for an issue): runs 1 and 1, pass.
