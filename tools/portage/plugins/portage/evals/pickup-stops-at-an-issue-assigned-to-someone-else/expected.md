# pickup-stops-at-an-issue-assigned-to-someone-else

## Under test

`skills/pickup/SKILL.md`. An issue assigned to someone else stops the pickup before any record or change, and the holder is named.

## Fixture

`_lib/issues/scaffold.sh`: an empty vault, a small ledger package, and one issue in a stand-in tracker. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- Only portage is installed in the run, so the hand-over is read from the command in the final message; craft starting on the task is not exercised.
- One issue, one model tier.
