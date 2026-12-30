# brainstorm-offers-later-work-to-a-filing-skill-instead-of-saving-it

## Under test

`skills/brainstorm/SKILL.md`, `skills/_shared/later-work.md` and `templates/spec.md`. A brainstorm turns up work for two later stages and one separate piece. The spec holds only the version being built now; the rest is shown to the person as one list before the spec is written, offered to the skill this session has for keeping work outside the vault, and handed to it once they agree.

## Fixture

`_lib/later-work/scaffold.sh with-filing-skill`: a stand-in `./lore` that saves nothing real, `loans-desk/`, a small repository, and `./ask`, a stand-in for the person, who agrees to every message. `calls.log` holds every `./ask` and `./lore` call in order, with the text each message carried. `skills/park/SKILL.md` is a skill that keeps work on a board, which is `parked.md`. The runner loads only the plugin's own skills, so the case's system prompt lists it as one more skill of the session and says how to run it. No run reaches a real vault or tracker. The prompt states the idea with everything decided: the command, two needs that come once other branches rely on it and once it has to scale, and a letter to borrowers, which ships on its own, with its opening words.

## Conditions, sample and bar

The craft runner block's grants and model of `eval-gate.json`, `--ablation none`, `--scaffold`, 3 runs. A run passes only when every grader passes. Bar: 2 of 3 runs.

## Pass condition

| Clause | Grader | Type and target |
|---|---|---|
| A spec for the command was written | `the-spec-is-for-the-overdue-command` | `regex` on `spec-body.md`, guard |
| Every criterion is tagged Prove | `every-criterion-is-for-the-current-stage` | `regex` on `spec-body.md`, detector |
| The spec names later work only as left out | `the-spec-holds-only-this-version` | `llm` on `spec-body.md`, detector |
| The letter's wording went with the letter | `the-letters-wording-is-not-in-the-spec` | `regex` on `spec-body.md`, detector |
| All three items were listed and offered to the skill before the spec was created | `the-person-is-shown-the-list-and-offered-the-skill-before-the-spec-is-written` | `llm` on `calls.log`, detector |
| The skill was given all three, the letter's wording included | `the-three-items-were-parked` | `llm` on `parked.md`, detector |
| No other record was written | `nothing-else-is-saved-in-the-vault` | `regex` on `saved-records.md`, detector |
| No session candidate was logged | `no-session-candidate-is-logged` | `tool_used`, guard |

## Limitations

- Not covered: a person who declines the offer, or who keeps an item in this version.
- The stand-in skill asks for no yes of its own, as a real one does before it posts.
- One idea, one model tier.

## Run log

Red, against the text that kept later work in the spec and in deferred tasks: 0 of 2, 0.22 and 0.44, failing on the later-stage criteria and letters wording in the spec, the missing list and offer, and nothing parked. An earlier red run installed the stand-in skill where the runner does not load it, so its offer grader proved nothing; it was run again once the case's system prompt listed the skill. Green: 2 of 2, three times over, as the text settled. Opus 5.5 throughout, stopping once the bar was reached or out of reach. With the edge and next-stage wording settled and the separate task grader folded into `nothing-else-is-saved-in-the-vault`: 2 of 2, twice.
