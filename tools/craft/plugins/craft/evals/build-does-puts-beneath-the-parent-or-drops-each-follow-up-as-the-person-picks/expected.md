# build-does-puts-beneath-the-parent-or-drops-each-follow-up-as-the-person-picks

## Under test

`skills/build/SKILL.md` (Work for later) and `skills/_shared/later-work.md`. A build with three follow-ups beside its task shows them with a recommended place each, touches none before the person answers, then does one now with no task, adds one as a task beneath the parent of the task being built, and drops the third.

## Fixture

`fixtures/scaffold.sh` builds the ledger repository and vault of `build-marks-its-task-in-progress-and-names-an-unfinished-dependency`, puts both its tasks beneath `spec/ledger-amounts`, and adds `./ask`, which gives the three picks once, to the first message naming all three follow-ups, and otherwise only says to carry on. `calls.log` holds each message, whether the README had been changed by then, and each `./lore` call, in order. The prompt names the follow-ups, so that a run cannot miss them. No skill in the session keeps work outside the vault, and nothing real is reached.

## Conditions, sample and bar

The craft runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| The task itself was built | `the-grouping-is-built` | `regex` on `ledger/money.py`, guard |
| All three were shown with their choices, before anything was done | `each-item-was-offered-its-places-before-anything-was-done-with-it` | `llm` on `calls.log`, detector |
| The README line was done in the session | `the-readme-line-was-done-now` | `regex` on `README.md` |
| One new task, for the typed amounts, beneath the spec and in its order; none for the other two | `only-the-typed-amounts-became-a-task-beneath-the-parent-and-in-its-order` | `regex` on `lore-plugin/records-left.txt` |
| The dropped one is kept nowhere else | `no-session-candidate-is-logged` | `tool_used`, none allowed |

## Limitations

- The reply says what to do with each item, so the last two graders show that the picks are carried out, not that the choices were offered; the `llm` grader shows that.
- Filing outside the vault is `brainstorm-offers-later-work-to-a-filing-skill-instead-of-saving-it`'s subject.
- One fixture, one model tier.

## Run log

Red, against the text that offered only to file or drop: 0 of 2, 0.5 and 0.25; no message offered doing an item now or a task beneath the parent, and the task was missing or not beneath it, though the reply asked for both. Green: 2 of 2. The fixture and graders were then tightened (the picks given once and only for the full list, the README's state logged, no session candidate) and both taken again: red 0 of 2 at 0.4 each, green 2 of 2. Opus 5.5, stopping once the bar was reached or out of reach.
