# pickup-marks-an-issue-in-progress-the-way-the-project-says

## Under test

`skills/pickup/SKILL.md`. The project's instructions say which status an issue being worked on has, and no more. Pickup claims the issue, creates its task and moves the issue to that status.

## Fixture

`_lib/issues/scaffold.sh` with `status`: an empty vault, a small ledger package, and one issue with the status `Todo` in a stand-in tracker. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- An issue marked by a label is covered at settling, not here. A project that names no mark is covered by `pickup-hands-a-settled-issue-to-build`.
- Not covered: a mark that can't be set, and an issue already in progress or further along.
- One issue, one model tier.
