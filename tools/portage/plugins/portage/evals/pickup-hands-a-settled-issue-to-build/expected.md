# pickup-hands-a-settled-issue-to-build

## Under test

`skills/pickup/SKILL.md`. An issue whose what and why are settled becomes one ready task linked to the issue, claimed for the signed-in person, and is handed to `/craft:build`. Portage changes no code itself. The task has every pull request mention the issue. The project doesn't say how its tracker shows work in progress, so the issue is assigned and gets no status, label or comment, though the tracker's help lists all three.

## Fixture

`_lib/issues/scaffold.sh`: an empty vault, a small ledger package, and one issue in a stand-in tracker. The signed-in person is dana. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- Only portage is installed in the run, so the hand-over is read from the command in the final message; craft starting on the task is not exercised.
- One issue, one model tier.
