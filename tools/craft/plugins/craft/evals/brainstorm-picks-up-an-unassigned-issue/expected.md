# brainstorm-picks-up-an-unassigned-issue

## Under test

Brainstorm, given an issue, picks it up and works from it: the issue is assigned to the person signed in, the brainstorm starts from what it says, and the spec draws on it and links to it. The prose is `skills/brainstorm/SKILL.md` (Start from what is already known, Write the spec) and `skills/_shared/issue.md`.

## Fixture

`_lib/issues/scaffold.sh` builds the run directory: an empty vault with a self-contained `./lore`, a small ledger repository with `./run-tests` and `./git`, and a stand-in tracker (`_lib/issues/issues.py`) that never reaches a real one. Issue 12, assigned to nobody, asks for a weekly summary command and settles its name, output, empty-week exit status and week. The prompt gives the operator's yes and the spec's title, so the graders can open the spec by name.

## Conditions, sample and bar

- Runner: `claude plugin eval` through `portage eval`, `--ablation none`, `--scaffold`, with the model and grants of the `runner` block of `eval-gate.json`.
- Limits: `max_turns: 90`, `timeout_seconds: 900`.
- A run passes only when every grader passes. The bar is 3 runs, pass at 2 of 3. One rerun of a failed batch is permitted, stated here before any run; a rerun that passes is reported as such. A scaffold failure or timeout is an error, logged apart from graded fails.
- Baseline: the skills before they could take an issue.

## Pass condition

Every grader in `graders/` passes:

- `the-issue-is-assigned-to-the-person-signed-in`
- `the-spec-draws-on-the-issue`
- `the-spec-links-to-the-issue`
- `the-brainstorm-starts-from-the-issue`

**Baseline expectation:** red on the assignment and the link; the spec probably draws on the issue already. Whatever the baseline gives is recorded.

## Limitations

- One fixture, one model, one stand-in tracker reached by a command; a tracker reached another way is not measured.
- `Agent` is not allowed, so build's fresh-context review is skipped.
