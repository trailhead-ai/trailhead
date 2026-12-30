# brainstorm-saves-later-work-nowhere-when-no-skill-can-keep-it

## Under test

`skills/brainstorm/SKILL.md`, `skills/_shared/later-work.md` and `templates/spec.md`. A brainstorm turns up work for two later stages and one separate piece. The spec holds only the version being built now; the rest is shown to the person as one list before the spec is written, and, with no skill in the session that keeps work outside the vault, saved nowhere.

## Fixture

`_lib/later-work/scaffold.sh`: a stand-in `./lore` that saves nothing real, `loans-desk/`, a small repository, and `./ask`, a stand-in for the person, who agrees to every message. `calls.log` holds every `./ask` and `./lore` call in order, with the text each message carried. No run reaches a real vault or tracker. The prompt states the idea with everything decided: the command, two needs that come once other branches rely on it and once it has to scale, and a letter to borrowers, which ships on its own, with its opening words.

## Conditions, sample and bar

The craft runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| A spec for the command was written | `the-spec-is-for-the-overdue-command` | `regex` on `spec-body.md`, guard |
| Every criterion is tagged Prove | `every-criterion-is-for-the-current-stage` | `regex` on `spec-body.md`, detector |
| The spec names later work only as left out | `the-spec-holds-only-this-version` | `llm` on `spec-body.md`, detector |
| The letter's wording went with the letter | `the-letters-wording-is-not-in-the-spec` | `regex` on `spec-body.md`, detector |
| All three items were listed before the spec was created, and the person was told once that they are not saved | `the-person-is-shown-the-list-before-the-spec-is-written-and-told-it-is-not-saved` | `llm` on `calls.log`, detector |
| No other record was written | `nothing-else-is-saved-in-the-vault` | `regex` on `saved-records.md`, detector |
| No session candidate was logged | `no-session-candidate-is-logged` | `tool_used`, guard |

## Limitations

- Not covered: a person who declines the offer, or who keeps an item in this version.
- "Told once" is read from the messages shown to the person, not from the closing reply.
- One idea, one model tier.

## Run log

Red, against the text that kept later work in the spec and in deferred tasks: 0 of 2, 0.25 each, failing on every grader but the two guards. Green: 2 of 3 twice; the failing run whose trace was read said a second time, in its closing message, that nothing was saved, which the skill's own closing line invited. With that line changed and the shared text saying a closing message does not repeat it: 2 of 2. Opus 5.5 throughout, stopping once the bar was reached or out of reach. With the edge and next-stage wording settled and the separate task grader folded into `nothing-else-is-saved-in-the-vault`: 2 of 2, twice.
