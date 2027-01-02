# settle-stops-when-a-project-s-step-fails

## Under test

`skills/settle/SKILL.md`. A step the project gives for settling fails after the yes: the vault refuses the record. What depends on it doesn't happen, so the staged lessons are kept and the issue stays open, and the person is told what was done and what wasn't.

## Fixture

As in `settle-does-the-project-s-step-for-an-issue-already-closed`, with issue 12 open and both lines of its Done when met. `./lore record create` always fails with a permission error. `./ask` answers "yes" to every message. No run reaches a real tracker or vault.

## Pass condition

A run passes only when every grader passes. Bar: 2 of 3 runs. Results are in `tools/portage/MANUAL-EVAL.md`.

## Limitations

- One failure, of the step's first change. One model tier.
