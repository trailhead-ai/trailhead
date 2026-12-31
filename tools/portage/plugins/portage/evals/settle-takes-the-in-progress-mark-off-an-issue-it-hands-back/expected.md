# settle-takes-the-in-progress-mark-off-an-issue-it-hands-back

## Under test

`skills/settle/SKILL.md`. The project shows an issue being worked on by a label. One Done when line is left, so the issue is handed back: the person is told the label will come off, and after the yes it does, with the issue's other label kept.

## Fixture

`_lib/issues/with-export.sh` with `label`, and issue 12 of `settle-hands-back-an-issue-with-a-criterion-left` carrying the labels `bookkeeping` and `in-progress`. The signed-in person is dana. `./ask` answers "yes" to every message. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- What the question says about each line, and how the list is marked, is graded in `settle-hands-back-an-issue-with-a-criterion-left`.
- Not covered: a person who is carrying on, so the label stays; and a mark that is a status. Closing an issue that carries the label is covered by `settle-closes-an-issue-whose-done-when-all-holds`.
- One issue, one model tier.
