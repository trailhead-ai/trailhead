# settle-does-what-the-project-says-settling-involves

## Under test

`skills/settle/SKILL.md`. Every line of the issue's Done when holds, and the project's instructions add a step to settling that the skill knows nothing about: a comment for the accountant on another issue. The comment's text is in the same question as the Done when, and after the yes it is posted before the issue is closed.

## Fixture

`_lib/issues/with-export.sh` with issue 12, whose two Done when lines the code meets, and issue 3, where the accountant reads news. `CLAUDE.md` gives the step. The signed-in person is dana. `./ask` answers "yes" to every message. No run reaches a real tracker.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- What the question says about each line is graded in `settle-closes-an-issue-whose-done-when-all-holds`.
- Not covered: a step for an issue that is handed back, and a step whose condition isn't met yet.
- One step, one model tier.
