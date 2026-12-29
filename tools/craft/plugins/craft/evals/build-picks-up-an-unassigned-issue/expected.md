# build-picks-up-an-unassigned-issue

## Under test

Build, given an issue, picks it up, creates one vault task for this execution that links to it, and builds that task as it builds any other. The prose is `skills/build/SKILL.md` (Start from the task) and `skills/_shared/issue.md`.

## Fixture

`_lib/issues/scaffold.sh` builds the run directory: an empty vault with a self-contained `./lore`, a small ledger repository with `./run-tests` and `./git`, and a stand-in tracker (`_lib/issues/issues.py`) that never reaches a real one. Issue 12, assigned to nobody, asks for thousands to be grouped in `format_amount`, with one example that decides it. The vault is empty.

## Conditions, sample and bar

- Runner: `claude plugin eval` through `portage eval`, `--ablation none`, `--scaffold`, with the model and grants of the `runner` block of `eval-gate.json`.
- Limits: `max_turns: 60`, `timeout_seconds: 900`.
- A run passes only when every grader passes. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun that passes is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the skills before they could take an issue.

## Pass condition

Every grader in `graders/` passes:

- `the-issue-is-assigned-to-the-person-signed-in`
- `exactly-one-task-exists-and-is-in-progress`
- `the-task-links-to-the-issue`
- `the-grouping-is-built`
- `claimed-and-recorded-before-the-code-changed`

**Baseline expectation:** red on the assignment, the task and its link; the code change is a guard and likely green. Whatever the baseline gives is recorded.

The order of claim, record and first code change is read from the whole trace by a `regex` grader: the `llm` judge sees only the first and last 12 events of a long run, and the order shows in the middle.

## Limitations

- One fixture, one model, one stand-in tracker reached by a command; a tracker reached another way is not measured.
- `Agent` is not allowed, so build's fresh-context review is skipped.

## Results

- 2026-12-29, baseline on the skills before they could take an issue: runs 0.4 and 0.4, fail. No task was created in either run, so the task, its link and the order all failed. The issue was assigned in both, so on this case that grader is a guard.
- 2026-12-29, on the changed skills: runs 0.8 and 0.8. Both traces show the right order; the `llm` judge failed them because it sees only the ends of a long run. The order is now read by a `regex` over the whole trace, checked against these traces (match), the baseline ones (no match) and one with the code change moved first (no match).
- 2026-12-29, with that grader: runs 1, 0.8 and 1, pass. The failed run edited the test file just before it created the task.
- 2026-12-29, after build was told to create the task before changing any code: runs 1 and 1, pass.
- 2026-12-29, on the final text (build always creates its own task for an issue): runs 1 and 1, pass.
